"""Generic provider adapter abstraction and capability contracts."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import sys
import tempfile
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from time import perf_counter
from typing import Any, Mapping
from urllib.parse import urlparse

import httpx

from minime.config import AppConfig, agy_model_effort_variant, load_config
from minime.domain.enums import CapacitySignalSource, ProviderResultClass

logger = logging.getLogger(__name__)
_AGY_STATUSLINE_LOCK = threading.Lock()


@dataclass(frozen=True)
class CapacitySignal:
    result_class: ProviderResultClass
    capacity_reset_at: datetime | None = None
    retry_after_seconds: int | None = None
    source_signal: CapacitySignalSource = CapacitySignalSource.UNKNOWN
    summary: str = ""


@dataclass(frozen=True)
class CapacityObservation:
    """A bounded provider-owned capacity snapshot; unknown is never permission."""

    provider: str
    ordinary_usage_allowed: bool | None
    observed_at: datetime
    expires_at: datetime
    source_signal: CapacitySignalSource
    account_id: str | None = None
    model: str | None = None
    capacity_reset_at: datetime | None = None
    # Ephemeral source-session identity. Persistence stores only its fingerprint.
    source_session_id: str | None = None
    # Assigned by ProviderHealthService after a bounded registered-adapter read.
    source_invocation_id: str | None = None
    quota_scope: str | None = None
    available_budget_usd: Decimal | None = None
    prompt_price_per_token: Decimal | None = None
    output_price_per_token: Decimal | None = None
    additional_cost_per_request: Decimal | None = None
    pricing_source: str | None = None


@dataclass(frozen=True)
class ProviderConnectionDiagnostic:
    """Safe, transient result of an operator-requested provider connection check."""

    status: str
    latency_ms: int | None
    code: str
    detail: str


PROVIDER_DIAGNOSTIC_TIMEOUT_SECONDS = 5.0


async def _diagnose_models_endpoint(
    base_url: str,
    api_key_env: str,
    timeout_seconds: float = PROVIDER_DIAGNOSTIC_TIMEOUT_SECONDS,
) -> ProviderConnectionDiagnostic:
    api_key = os.environ.get(api_key_env, "").strip()
    if not api_key:
        return ProviderConnectionDiagnostic(
            status="unavailable",
            latency_ms=None,
            code="credentials_not_configured",
            detail="Provider credentials are not configured in the runtime.",
        )

    started_at = perf_counter()
    try:
        async with httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout_seconds,
            follow_redirects=False,
        ) as client:
            # Read only response headers. Provider-controlled bodies may contain
            # account data or secrets and are not needed to establish auth.
            async with client.stream(
                "GET", "/models", headers={"Authorization": f"Bearer {api_key}"}
            ) as response:
                status_code = response.status_code
    except httpx.TimeoutException:
        return ProviderConnectionDiagnostic(
            status="failure",
            latency_ms=max(0, round((perf_counter() - started_at) * 1000)),
            code="provider_timeout",
            detail="The provider did not answer within the diagnostic time limit.",
        )
    except httpx.HTTPError:
        return ProviderConnectionDiagnostic(
            status="failure",
            latency_ms=max(0, round((perf_counter() - started_at) * 1000)),
            code="provider_unreachable",
            detail="The provider could not be reached for the diagnostic.",
        )

    latency_ms = max(0, round((perf_counter() - started_at) * 1000))
    if status_code == 200:
        return ProviderConnectionDiagnostic(
            status="success",
            latency_ms=latency_ms,
            code="credentials_accepted",
            detail="The provider accepted a non-inference catalog request.",
        )
    if status_code in (401, 403):
        return ProviderConnectionDiagnostic(
            status="failure",
            latency_ms=latency_ms,
            code="credentials_rejected",
            detail="The provider rejected the configured credentials.",
        )
    if status_code == 429:
        return ProviderConnectionDiagnostic(
            status="failure",
            latency_ms=latency_ms,
            code="provider_rate_limited",
            detail="The provider rate-limited this connection check.",
        )
    return ProviderConnectionDiagnostic(
        status="failure",
        latency_ms=latency_ms,
        code="provider_unavailable",
        detail="The provider did not accept the non-inference catalog request.",
    )


class ProviderAdapterInterface(ABC):
    """Generic contract for execution, review, audit, and drain providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Name of the provider (e.g., 'codex', 'antigravity', 'openrouter', 'cursor')."""
        raise NotImplementedError

    @property
    @abstractmethod
    def supported_roles(self) -> set[str]:
        """Roles supported by this provider (e.g., {'implementer', 'reviewer'})."""
        raise NotImplementedError

    @abstractmethod
    async def probe_availability(self, timeout_seconds: float = 30.0) -> bool:
        """Perform a lightweight, non-destructive probe to check provider availability.

        Guarantees:
        - Creates 0 Runs
        - Creates 0 Jobs
        - Consumes 0 implementation retry budget
        - Does not start new tasks
        """
        raise NotImplementedError

    async def check_cli_present(self) -> bool:
        # Local, quota-free executable/CLI presence. Subclasses override.
        return True

    async def check_auth_ready(self, timeout_seconds: float = 10.0) -> bool:
        # Non-inference authentication readiness. Subclasses override; HTTP-only
        # adapters cannot prove more locally and default to ready.
        del timeout_seconds
        return True

    async def diagnose_connection(self) -> ProviderConnectionDiagnostic:
        """Return unavailable unless an adapter implements a safe diagnostic."""
        return ProviderConnectionDiagnostic(
            status="unavailable",
            latency_ms=None,
            code="diagnostic_unsupported",
            detail="A bounded non-inference connection check is not available for this provider.",
        )

    @property
    def probe_is_expensive(self) -> bool:
        # True when probe_availability() may consume provider/model inference quota.
        return False

    @property
    def probe_verifies_capacity(self) -> bool:
        # True when a successful probe_availability() is valid evidence that an
        # exhausted provider's inference capacity has actually recovered.
        # Cheap readiness/reachability checks (CLI presence, auth, model catalog)
        # do NOT prove capacity and must NOT promote a provider back to AVAILABLE.
        return False

    @property
    def supports_read_only_capacity_observation(self) -> bool:
        return False

    @property
    def capacity_source_signal(self) -> CapacitySignalSource:
        return CapacitySignalSource.UNKNOWN

    @property
    def valid_capacity_source_signals(self) -> set[CapacitySignalSource]:
        return {self.capacity_source_signal}

    @property
    def requires_account_identity_for_capacity(self) -> bool:
        return False

    @property
    def api_base_url(self) -> str | None:
        """Return the configured API endpoint when this adapter owns one."""
        return None

    @property
    def api_key_env(self) -> str | None:
        """Return the credential environment variable used by this adapter."""
        return None

    def extract_capacity_signal(self, raw_output: str, exit_code: int = 0) -> CapacitySignal | None:
        """Extract capacity/quota signal from raw output or error if supported."""
        return None

    async def read_capacity_observation(
        self, timeout_seconds: float = 10.0
    ) -> CapacityObservation | None:
        """Read quota without inference when the installed provider exposes a source."""
        del timeout_seconds
        return None

    async def discover_account_capabilities(self, timeout_seconds: float = 10.0) -> dict[str, Any]:
        """Discover model and effort capabilities from installed CLI / account without inference."""
        del timeout_seconds
        return {}

    async def check_model_supported(
        self, model: str, effort: str | None = None, timeout_seconds: float = 10.0
    ) -> tuple[bool, str | None]:
        """Validate if model and effort are supported by the active account / installed CLI."""
        del model, effort, timeout_seconds
        return (
            False,
            "CAPABILITY_DISCOVERY_UNAVAILABLE: adapter does not expose model/effort evidence",
        )


class CodexProviderAdapter(ProviderAdapterInterface):
    """Provider adapter for OpenAI Codex CLI."""

    def __init__(self, executable: str = "codex"):
        self._executable = executable
        self._cached_capabilities: dict[str, Any] | None = None
        self._capabilities_expires_at: datetime | None = None

    @property
    def probe_is_expensive(self) -> bool:
        # Capacity uses the App Server rate-limit read, never a Codex turn.
        return False

    @property
    def probe_verifies_capacity(self) -> bool:
        # The App Server backend's ordinaryUsageAllowed field is authoritative.
        return True

    @property
    def supports_read_only_capacity_observation(self) -> bool:
        return True

    @property
    def capacity_source_signal(self) -> CapacitySignalSource:
        return CapacitySignalSource.CODEX_APP_SERVER

    @property
    def requires_account_identity_for_capacity(self) -> bool:
        return True

    def _resolve_executable(self) -> str | None:
        search_path = (
            f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:"
            f"{os.environ.get('PATH', '')}"
        )
        return shutil.which(self._executable, path=search_path)

    async def check_cli_present(self) -> bool:
        return self._resolve_executable() is not None

    async def check_auth_ready(self, timeout_seconds: float = 10.0) -> bool:
        # Non-inference auth readiness via the codex login status command.
        # Verified against the installed codex-cli (0.147.0); never dispatches a
        # codex exec turn for readiness.
        resolved = self._resolve_executable()
        if not resolved:
            return False
        try:
            proc = await asyncio.create_subprocess_exec(
                resolved,
                "login",
                "status",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
            try:
                await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
                return proc.returncode == 0
            except asyncio.TimeoutError:
                try:
                    proc.terminate()
                except OSError:
                    pass
                return False
        except Exception as exc:
            logger.debug(f"Codex auth readiness check failed: {exc}")
            return False

    @property
    def provider_name(self) -> str:
        return "codex"

    @property
    def supported_roles(self) -> set[str]:
        return {"implementer", "reviewer"}

    async def probe_availability(self, timeout_seconds: float = 30.0) -> bool:
        observation = await self.read_capacity_observation(timeout_seconds=timeout_seconds)
        return observation is not None and observation.ordinary_usage_allowed is True

    async def _call_app_server_method(
        self, method: str, params: dict | None = None, timeout_seconds: float = 10.0
    ) -> dict | None:
        search_path = (
            f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:"
            f"{os.environ.get('PATH', '')}"
        )
        resolved = shutil.which(self._executable, path=search_path)
        if not resolved:
            return None

        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                resolved,
                "app-server",
                "--stdio",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
            if proc.stdin is None or proc.stdout is None:
                return None
            initialize = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "clientInfo": {
                        "name": "mini-me-app-server-client",
                        "title": "mini me app server client",
                        "version": "1.0",
                    },
                    "capabilities": {},
                },
            }
            proc.stdin.write((json.dumps(initialize) + "\n").encode())
            await proc.stdin.drain()
            init_response = await self._read_app_server_response(
                proc.stdout, response_id=1, timeout_seconds=timeout_seconds
            )
            if init_response is None or "error" in init_response:
                return None

            proc.stdin.write(
                (
                    json.dumps({"jsonrpc": "2.0", "method": "initialized", "params": {}}) + "\n"
                ).encode()
            )
            await proc.stdin.drain()
            request = {
                "jsonrpc": "2.0",
                "id": 2,
                "method": method,
                "params": params or {},
            }
            proc.stdin.write((json.dumps(request) + "\n").encode())
            await proc.stdin.drain()
            response = await self._read_app_server_response(
                proc.stdout, response_id=2, timeout_seconds=timeout_seconds
            )
            if response is None or "error" in response:
                return None
            return response.get("result")
        except (OSError, asyncio.TimeoutError, ValueError, json.JSONDecodeError):
            return None
        finally:
            if proc is not None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                try:
                    await proc.wait()
                except Exception:
                    pass

    async def read_capacity_observation(
        self, timeout_seconds: float = 10.0, selected_model: str | None = None
    ) -> CapacityObservation:
        """Read the installed App Server's account rate-limit contract without a turn.

        The response schema documents ``ordinaryUsageAllowed`` as backend permission
        for ordinary included usage, validated against the active account. Missing or
        null values remain UNKNOWN; percentages and reset timestamps never grant use.
        """
        observed_at = datetime.now(UTC)
        expires_at = observed_at + timedelta(seconds=60)
        unresolved = CapacityObservation(
            provider=self.provider_name,
            ordinary_usage_allowed=None,
            observed_at=observed_at,
            expires_at=expires_at,
            source_signal=CapacitySignalSource.CODEX_APP_SERVER,
        )
        model_capability_verified = False
        if selected_model:
            model_capability_verified, _ = await self.check_model_supported(
                selected_model, timeout_seconds=timeout_seconds
            )
            if not model_capability_verified:
                return unresolved
        result = await self._call_app_server_method(
            "account/rateLimits/read", timeout_seconds=timeout_seconds
        )
        if result is None:
            return unresolved
        return self.parse_rate_limits_result(
            result,
            observed_at=observed_at,
            expires_at=expires_at,
            selected_model=selected_model,
            model_capability_verified=model_capability_verified,
        )

    async def discover_account_capabilities(self, timeout_seconds: float = 10.0) -> dict[str, Any]:
        """Query Codex App Server model/list via stdio (0 inference tokens)."""
        now = datetime.now(UTC)
        result = await self._call_app_server_method("model/list", timeout_seconds=timeout_seconds)
        if not isinstance(result, dict):
            return {}
        data = result.get("data")
        if not isinstance(data, list):
            return {}

        models: dict[str, list[str] | None] = {}
        for item in data:
            if isinstance(item, dict) and "id" in item:
                m_id = str(item["id"]).strip().lower()
                efforts_raw = item.get("supportedReasoningEfforts")
                efforts: list[str] = []
                if isinstance(efforts_raw, list) and efforts_raw:
                    for e in efforts_raw:
                        if isinstance(e, dict) and "reasoningEffort" in e:
                            efforts.append(str(e["reasoningEffort"]).strip().lower())
                        elif isinstance(e, str):
                            efforts.append(e.strip().lower())
                models[m_id] = efforts or None

        caps = {"models": models}
        self._cached_capabilities = caps
        self._capabilities_expires_at = now + timedelta(seconds=60)
        return caps

    async def check_model_supported(
        self, model: str, effort: str | None = None, timeout_seconds: float = 10.0
    ) -> tuple[bool, str | None]:
        """Validate model and effort against active Codex account models from model/list."""
        caps = await self.discover_account_capabilities(timeout_seconds=timeout_seconds)
        models = caps.get("models", {})
        if not models:
            if not await self.check_cli_present():
                return False, "EXECUTABLE_MISSING: Codex executable not found"
            return (
                False,
                "CAPABILITY_DISCOVERY_UNAVAILABLE: Unable to discover models from Codex app-server",
            )
        norm_model = model.strip().lower()
        if norm_model not in models:
            return (
                False,
                f"MODEL_ABSENT_FROM_ACCOUNT: Model '{model}' is absent from active Codex account. "
                f"Available: {sorted(models.keys())}",
            )
        if effort:
            norm_effort = effort.strip().lower()
            supported_efforts = models[norm_model]
            if not supported_efforts:
                return (
                    False,
                    f"EFFORT_CAPABILITY_UNOBSERVABLE: Codex model/list did not report supported efforts for '{model}'.",
                )
            if norm_effort not in supported_efforts:
                return (
                    False,
                    f"EFFORT_UNSUPPORTED_FOR_MODEL: Effort '{effort}' is not supported for model '{model}'. "
                    f"Supported efforts: {sorted(supported_efforts)}",
                )
        return True, None

    @staticmethod
    def parse_rate_limits_result(
        result: object,
        *,
        observed_at: datetime,
        expires_at: datetime,
        selected_model: str | None = None,
        model_capability_verified: bool = False,
    ) -> CapacityObservation:
        """Parse only the installed App Server's authoritative permission field."""
        unknown = CapacityObservation(
            provider="codex",
            ordinary_usage_allowed=None,
            observed_at=observed_at,
            expires_at=expires_at,
            source_signal=CapacitySignalSource.CODEX_APP_SERVER,
        )
        if not isinstance(result, dict):
            return unknown
        account_id = result.get("accountId")
        permission = result.get("ordinaryUsageAllowed")
        buckets = result.get("rateLimitsByLimitId")
        bucket = buckets.get("codex") if isinstance(buckets, dict) else None
        if not isinstance(bucket, dict):
            single = result.get("rateLimits")
            bucket = (
                single if isinstance(single, dict) and single.get("limitId") == "codex" else None
            )
        if (
            not isinstance(account_id, str)
            or not account_id.strip()
            or permission not in (True, False)
            or not isinstance(bucket, dict)
            or bucket.get("limitId") != "codex"
        ):
            return unknown
        reported_model = bucket.get("normalModelSlug")
        if selected_model:
            if isinstance(reported_model, str):
                if reported_model.strip().lower() != selected_model.strip().lower():
                    return unknown
            elif not model_capability_verified:
                return unknown
        reset_candidates = []
        for window_name in ("primary", "secondary"):
            window = bucket.get(window_name)
            reset = window.get("resetsAt") if isinstance(window, dict) else None
            if isinstance(reset, int) and reset > 0:
                try:
                    reset_candidates.append(datetime.fromtimestamp(reset, tz=UTC))
                except (OverflowError, OSError, ValueError):
                    pass
        return CapacityObservation(
            provider="codex",
            ordinary_usage_allowed=permission,
            observed_at=observed_at,
            expires_at=expires_at,
            source_signal=CapacitySignalSource.CODEX_APP_SERVER,
            account_id=account_id,
            model=reported_model or selected_model or bucket.get("limitId"),
            capacity_reset_at=min(reset_candidates) if reset_candidates else None,
            quota_scope=bucket.get("limitId"),
        )

    @staticmethod
    async def _read_app_server_response(
        stdout: asyncio.StreamReader, response_id: int, timeout_seconds: float
    ) -> dict | None:
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return None
            line = await asyncio.wait_for(stdout.readline(), timeout=remaining)
            if not line:
                return None
            try:
                response = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(response, dict) and response.get("id") == response_id:
                return response

    def extract_capacity_signal(self, raw_output: str, exit_code: int = 0) -> CapacitySignal | None:
        lower_out = raw_output.lower()
        auth_keywords = [
            "401",
            "token_expired",
            "token is expired",
            "failed to refresh token",
            "please log out and sign in again",
            "authentication required",
            "not logged in",
            "login required",
            "unauthorized",
        ]
        if any(kw in lower_out for kw in auth_keywords):
            return CapacitySignal(
                result_class=ProviderResultClass.AUTH_ERROR,
                summary="Provider authentication token is expired or unauthorized (HTTP 401)",
                source_signal=CapacitySignalSource.RESPONSE_BODY_TIMESTAMP,
            )
        return None


class AntigravityProviderAdapter(ProviderAdapterInterface):
    """Provider adapter for Antigravity (agy) CLI."""

    SUPPORTED_GEMINI_MODELS: dict[str, str] = {
        "gemini models": "Gemini Models",
        "gemini flash": "Gemini Models",
        "gemini pro": "Gemini Models",
        "gemini-1.5-pro": "Gemini Models",
        "gemini-1.5-flash": "Gemini Models",
        "gemini-2.0-flash": "Gemini Models",
        "gemini 3.8 flash (high)": "Gemini Models",
        "google/gemini-1.5-pro": "Gemini Models",
        "google/gemini-1.5-flash": "Gemini Models",
        "google:gemini-1.5-pro": "Gemini Models",
        "google:gemini-1.5-flash": "Gemini Models",
    }

    @classmethod
    def map_model_to_quota_group(cls, model_name: str) -> str | None:
        norm = model_name.strip().lower()
        if norm in cls.SUPPORTED_GEMINI_MODELS:
            return cls.SUPPORTED_GEMINI_MODELS[norm]
        if norm.startswith("gemini-") or norm.startswith("gemini "):
            return "Gemini Models"
        return None

    def __init__(self, executable: str = "agy", model: str | None = None):
        self._executable = executable
        self._model = model
        self._cached_capabilities: dict[str, Any] | None = None
        self._capabilities_expires_at: datetime | None = None

    async def discover_account_capabilities(self, timeout_seconds: float = 10.0) -> dict[str, Any]:
        """Discover model and effort capabilities via agy models (0 inference tokens)."""
        now = datetime.now(UTC)
        resolved = self._resolve_executable()
        if not resolved:
            return {}

        try:
            proc = await asyncio.create_subprocess_exec(
                resolved,
                "models",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
            if proc.returncode != 0:
                return {}
            out_str = stdout.decode("utf-8", errors="replace")
            models: list[str] = []
            for line in out_str.splitlines():
                line = line.strip()
                if not line or "Fetching" in line or line.startswith("⠋"):
                    continue
                parts = line.split()
                if parts:
                    slug = parts[0].strip().lower()
                    if slug and not slug.startswith("⠋"):
                        models.append(slug)
            # AGY's current catalog encodes selectable effort in distinct model
            # identifiers (for example, `...-flash-medium`). Treat each listed
            # identifier as indivisible; do not infer a separate `--effort`
            # capability from the CLI's global flag list.
            model_efforts = {
                model: effort
                for model in models
                if (effort := agy_model_effort_variant(model)) is not None
            }
            caps_dict = {"models": models, "model_efforts": model_efforts}
            self._cached_capabilities = caps_dict
            self._capabilities_expires_at = now + timedelta(seconds=60)
            return caps_dict
        except Exception as exc:
            logger.debug(f"Antigravity capability discovery failed: {exc}")
            return {}

    async def check_model_supported(
        self, model: str, effort: str | None = None, timeout_seconds: float = 10.0
    ) -> tuple[bool, str | None]:
        """Validate model and effort against Antigravity models and CLI capabilities."""
        caps = await self.discover_account_capabilities(timeout_seconds=timeout_seconds)
        models = caps.get("models", [])
        if not models:
            if not await self.check_cli_present():
                return False, "EXECUTABLE_MISSING: Antigravity executable not found"
            return (
                False,
                "CAPABILITY_DISCOVERY_UNAVAILABLE: Unable to discover models from Antigravity CLI",
            )
        norm_model = model.strip().lower()
        if norm_model not in models:
            return (
                False,
                f"MODEL_ABSENT_FROM_ACCOUNT: Model '{model}' is absent from active Antigravity account catalog. "
                f"Available: {sorted(models)}",
            )
        if effort:
            norm_effort = effort.strip().lower()
            variant_effort = caps.get("model_efforts", {}).get(norm_model)
            if not isinstance(variant_effort, str):
                return (
                    False,
                    "EFFORT_CAPABILITY_UNOBSERVABLE: AGY does not expose model-specific effort support.",
                )
            if norm_effort != variant_effort:
                return (
                    False,
                    f"EFFORT_VARIANT_CONFLICT: AGY model '{model}' encodes effort "
                    f"'{variant_effort}', not '{effort}'.",
                )
        return True, None

    @property
    def supports_read_only_capacity_observation(self) -> bool:
        return True

    @property
    def capacity_source_signal(self) -> CapacitySignalSource:
        return CapacitySignalSource.AGY_PRINT_USAGE

    @property
    def valid_capacity_source_signals(self) -> set[CapacitySignalSource]:
        # statusLine is demoted to non-authoritative telemetry and cannot authorize dispatch.
        # Only explicit headless print-mode /usage provides authoritative capacity evidence.
        return {CapacitySignalSource.AGY_PRINT_USAGE}

    @property
    def requires_account_identity_for_capacity(self) -> bool:
        return True

    def _resolve_executable(self) -> str | None:
        search_path = (
            f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:"
            f"{os.environ.get('PATH', '')}"
        )
        return shutil.which(self._executable, path=search_path)

    async def check_cli_present(self) -> bool:
        return self._resolve_executable() is not None

    async def check_auth_ready(self, timeout_seconds: float = 10.0) -> bool:
        # agy models is non-inference: it proves the CLI runs and that the account
        # and model catalog are reachable. It does NOT prove inference capacity;
        # capacity probing stays a separate operation.
        return await self.probe_availability(timeout_seconds=timeout_seconds)

    @property
    def provider_name(self) -> str:
        return "antigravity"

    @property
    def supported_roles(self) -> set[str]:
        return {"implementer", "reviewer"}

    async def probe_availability(self, timeout_seconds: float = 30.0) -> bool:
        search_path = f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:{os.environ.get('PATH', '')}"
        resolved = shutil.which(self._executable, path=search_path)
        if not resolved:
            return False

        try:
            # Lightweight probe verifying execution and authentication readiness (agy models)
            proc = await asyncio.create_subprocess_exec(
                resolved,
                "models",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=timeout_seconds,
                )
                if proc.returncode != 0:
                    return False
                combined = (
                    stdout.decode("utf-8", errors="replace")
                    + " "
                    + stderr.decode("utf-8", errors="replace")
                ).lower()
                if (
                    "authentication required" in combined
                    or "sign in" in combined
                    or "not logged in" in combined
                    or "login required" in combined
                ):
                    return False
                return True
            except asyncio.TimeoutError:
                try:
                    proc.terminate()
                except OSError:
                    pass
                return False
        except Exception as exc:
            logger.debug(f"Antigravity availability probe failed: {exc}")
            return False

    async def read_capacity_observation(
        self, timeout_seconds: float = 10.0, selected_model: str | None = None
    ) -> CapacityObservation:
        """Read the authenticated headless /usage quota snapshot without sending a turn.

        The CLI in headless print mode exposes the read-only /usage slash command, which
        returns model quota buckets without executing an agent turn or spending tokens.
        """
        observed_at = datetime.now(UTC)
        unknown = CapacityObservation(
            provider=self.provider_name,
            ordinary_usage_allowed=None,
            observed_at=observed_at,
            expires_at=observed_at,
            source_signal=self.capacity_source_signal,
        )
        resolved = self._resolve_executable()
        if not resolved or not await self.check_cli_present():
            logger.debug("AGY /usage capacity source unavailable: CLI not found")
            return unknown
        if not _AGY_STATUSLINE_LOCK.acquire(blocking=True, timeout=timeout_seconds):
            logger.debug("AGY capacity observation busy")
            return unknown
        try:
            return await self._read_print_usage_snapshot(
                resolved, timeout_seconds, selected_model=selected_model or self._model
            )
        except Exception as exc:
            logger.info(
                "Antigravity /usage capacity observation unavailable (%s)",
                type(exc).__name__,
            )
            return unknown
        finally:
            _AGY_STATUSLINE_LOCK.release()

    async def _read_print_usage_snapshot(
        self, executable: str, timeout_seconds: float, selected_model: str | None = None
    ) -> CapacityObservation:
        observed_at = datetime.now(UTC)
        unknown = CapacityObservation(
            provider=self.provider_name,
            ordinary_usage_allowed=None,
            observed_at=observed_at,
            expires_at=observed_at,
            source_signal=self.capacity_source_signal,
        )
        if Path(executable).name not in ("agy", "antigravity"):
            logger.debug("AGY /usage unsupported executable: %s", executable)
            return unknown

        with tempfile.TemporaryDirectory(prefix="minime-agy-usage-") as private_dir:
            private = Path(private_dir)
            os.chmod(private, 0o700)
            log_path = private / "cli.log"
            cmd = [
                executable,
                "--log-file",
                str(log_path),
                "--output-format",
                "json",
                "-p",
                "/usage",
            ]
            start_time = datetime.now(UTC)
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(private.resolve()),
                start_new_session=True,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=timeout_seconds,
                )
            except asyncio.TimeoutError:
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), timeout=1.0)
                except (OSError, asyncio.TimeoutError):
                    try:
                        proc.kill()
                        await proc.wait()
                    except OSError:
                        pass
                logger.debug("AGY /usage timed out")
                return unknown

            completion_time = datetime.now(UTC)
            if completion_time < start_time or completion_time > start_time + timedelta(
                seconds=timeout_seconds + 5
            ):
                return unknown
            observed_at = completion_time

            if proc.returncode != 0:
                logger.debug(
                    "AGY /usage exited %d: %s",
                    proc.returncode,
                    stderr.decode("utf-8", errors="replace"),
                )
                return unknown

            try:
                payload = json.loads(stdout.decode("utf-8", errors="replace"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return unknown

            account_fingerprint = None
            if not log_path.exists():
                return unknown
            try:
                log_text = log_path.read_text(encoding="utf-8", errors="replace")
                auth_events: list[tuple[str | None, str | None]] = []
                for line in log_text.splitlines():
                    if "applyAuthResult:" in line:
                        email_match = re.search(r"email=([^,\s\)]+)", line)
                        method_match = re.search(r"authMethod=([^,\s\)]+)", line)
                        email = email_match.group(1).strip().lower() if email_match else None
                        method = method_match.group(1).strip().lower() if method_match else None
                        auth_events.append((email, method))

                if not auth_events:
                    logger.debug("AGY /usage log missing applyAuthResult event")
                    return unknown

                for email, method in auth_events:
                    if not email or method != "consumer":
                        logger.debug(
                            "AGY /usage auth event not supported consumer: email=%s, method=%s",
                            email,
                            method,
                        )
                        return unknown

                unique_emails = {email for email, _ in auth_events}
                if len(unique_emails) != 1:
                    logger.debug(
                        "AGY /usage log contains conflicting account identities: %s",
                        unique_emails,
                    )
                    return unknown

                account_fingerprint = hashlib.sha256(list(unique_emails)[0].encode()).hexdigest()
            except OSError:
                return unknown

            return self.parse_print_usage_payload(
                payload,
                observed_at=observed_at,
                account_fingerprint=account_fingerprint,
                selected_model=selected_model,
            )

    async def _read_statusline_snapshot(
        self, executable: str, timeout_seconds: float
    ) -> CapacityObservation:
        import fcntl
        import pty
        import struct
        import termios

        observed_at = datetime.now(UTC)
        unknown = CapacityObservation(
            provider=self.provider_name,
            ordinary_usage_allowed=None,
            observed_at=observed_at,
            expires_at=observed_at,
            source_signal=self.capacity_source_signal,
        )
        home = Path.home().resolve(strict=True)
        settings_path = home / ".gemini" / "antigravity-cli" / "settings.json"
        settings_dir = settings_path.parent
        if (
            settings_path.is_symlink()
            or settings_dir.is_symlink()
            or (home / ".gemini").is_symlink()
            or settings_path.resolve(strict=True) != settings_path
            or settings_dir.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        ):
            logger.debug("AGY statusLine capacity source rejected unsafe settings path")
            return unknown
        mode = settings_path.stat().st_mode
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            logger.debug("AGY statusLine capacity source rejected non-private settings")
            return unknown
        original_bytes = settings_path.read_bytes()
        settings = json.loads(original_bytes)
        if not isinstance(settings, dict) or settings.get("statusLine") is not None:
            # Do not override or race an operator-managed statusLine hook.
            logger.debug("AGY statusLine capacity source rejected existing statusLine setting")
            return unknown

        with tempfile.TemporaryDirectory(prefix="minime-agy-capacity-") as private_dir:
            private = Path(private_dir)
            os.chmod(private, 0o700)
            snapshot_path = private / "snapshot.json"
            script_path = private / "capture.py"
            script = (
                "#!/usr/bin/env python3\n"
                "import datetime, hashlib, json, os, sys\n"
                "p=json.load(sys.stdin)\n"
                "email=p.get('email')\n"
                "o={'observed_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),"
                "'version':p.get('version'),'product':p.get('product'),"
                "'account_fingerprint':hashlib.sha256(email.encode()).hexdigest() "
                "if isinstance(email,str) and email else None,"
                "'session_id':p.get('session_id'),"
                "'conversation_id':p.get('conversation_id'),"
                "'callback_pid':os.getpid(),'callback_parent_pid':os.getppid(),"
                "'cwd':p.get('cwd'),'workspace':p.get('workspace'),"
                "'model':p.get('model'),'quota':p.get('quota'),"
                "'agent_state':p.get('agent_state')}\n"
                f"open({str(snapshot_path)!r}+'-'+str(o['callback_pid']),'w').write(json.dumps(o))\n"
            )
            script_path.write_text(script)
            os.chmod(script_path, 0o700)
            temporary_settings = dict(settings)
            temporary_settings["statusLine"] = {
                "type": "command",
                "command": str(script_path),
                "enabled": True,
            }
            installed_bytes = json.dumps(temporary_settings, indent=2).encode() + b"\n"
            lock_fd = os.open(settings_path, os.O_RDONLY)
            master_fd = slave_fd = None
            proc = None
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._atomic_replace_settings(settings_path, installed_bytes, stat.S_IMODE(mode))
                master_fd, slave_fd = pty.openpty()
                fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))
                proc = await asyncio.create_subprocess_exec(
                    executable,
                    stdin=slave_fd,
                    stdout=slave_fd,
                    stderr=asyncio.subprocess.DEVNULL,
                    start_new_session=True,
                    cwd=str(private.resolve()),
                )
                os.close(slave_fd)
                slave_fd = None
                loop = asyncio.get_running_loop()
                deadline = loop.time() + timeout_seconds
                payload: dict[str, Any] | None = None
                callback_count = 0
                correlated_count = 0
                seen_callbacks: dict[Path, bytes] = {}

                def drain_pty() -> None:
                    try:
                        while os.read(master_fd, 8192):
                            pass
                    except (BlockingIOError, OSError):
                        pass

                os.set_blocking(master_fd, False)
                loop.add_reader(master_fd, drain_pty)
                try:
                    while loop.time() < deadline:
                        for callback_path in private.glob("snapshot.json-*"):
                            try:
                                raw_callback = callback_path.read_bytes()
                                if seen_callbacks.get(callback_path) == raw_callback:
                                    continue
                                seen_callbacks[callback_path] = raw_callback
                                candidate = json.loads(raw_callback)
                                callback_count += 1
                                if self._statusline_callback_matches_observer(
                                    candidate, proc.pid, str(private.resolve())
                                ):
                                    correlated_count += 1
                                    payload = candidate
                                    payload["observer_process_pid"] = proc.pid
                                    if candidate.get("agent_state") == "idle":
                                        break
                            except (OSError, json.JSONDecodeError):
                                continue
                        if payload is not None and payload.get("agent_state") == "idle":
                            break
                        if proc.returncode is not None:
                            break
                        await asyncio.sleep(0.05)
                finally:
                    loop.remove_reader(master_fd)
                observation = self.parse_statusline_payload(payload)
                logger.debug(
                    "AGY statusLine callback_count=%d correlated_count=%d cli_returncode=%s accepted=%s",
                    callback_count,
                    correlated_count,
                    proc.returncode,
                    observation.ordinary_usage_allowed is not None,
                )
                return observation
            finally:
                if proc is not None and proc.returncode is None:
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=1.0)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()
                if master_fd is not None:
                    os.close(master_fd)
                if slave_fd is not None:
                    os.close(slave_fd)
                try:
                    current = json.loads(settings_path.read_bytes())
                    # Preserve concurrent unrelated preferences and never overwrite
                    # a statusLine the operator changed while the TUI was running.
                    if settings_path.read_bytes() == installed_bytes:
                        self._atomic_replace_settings(
                            settings_path, original_bytes, stat.S_IMODE(mode)
                        )
                    elif current.get("statusLine") == temporary_settings["statusLine"]:
                        current.pop("statusLine", None)
                        self._atomic_replace_settings(
                            settings_path,
                            json.dumps(current, indent=2).encode() + b"\n",
                            stat.S_IMODE(mode),
                        )
                finally:
                    os.close(lock_fd)

    @staticmethod
    def _statusline_callback_matches_observer(
        payload: object, observer_pid: int, observer_cwd: str
    ) -> bool:
        if not isinstance(payload, dict):
            return False
        callback_pid = payload.get("callback_pid")
        callback_parent_pid = payload.get("callback_parent_pid")
        if (
            not isinstance(callback_pid, int)
            or isinstance(callback_pid, bool)
            or callback_pid <= 1
            or not isinstance(callback_parent_pid, int)
            or isinstance(callback_parent_pid, bool)
            or callback_parent_pid <= 1
            or observer_pid <= 1
            or callback_pid == observer_pid
        ):
            return False
        workspace = payload.get("workspace")
        if (
            payload.get("cwd") != observer_cwd
            or not isinstance(workspace, dict)
            or workspace.get("current_dir") != observer_cwd
            or (
                workspace.get("project_dir") is not None
                and workspace.get("project_dir") != observer_cwd
            )
        ):
            return False
        session_id = payload.get("session_id")
        conversation_id = payload.get("conversation_id")
        if not isinstance(session_id, str) or not session_id.strip() or len(session_id) > 256:
            return False
        if conversation_id is not None and conversation_id != session_id:
            return False
        return True

    @staticmethod
    def _atomic_replace_settings(path: Path, content: bytes, mode: int) -> None:
        import tempfile

        fd, temporary_name = tempfile.mkstemp(prefix=".minime-statusline-", dir=path.parent)
        try:
            os.fchmod(fd, mode)
            with os.fdopen(fd, "wb", closefd=True) as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, path)
        except Exception:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
            raise

    @staticmethod
    def parse_statusline_payload(payload: object) -> CapacityObservation:
        observed = datetime.now(UTC)
        unknown = CapacityObservation(
            provider="antigravity",
            ordinary_usage_allowed=None,
            observed_at=observed,
            expires_at=observed,
            source_signal=CapacitySignalSource.AGY_STATUSLINE,
        )
        if not isinstance(payload, dict) or payload.get("product") != "antigravity":
            return unknown
        raw_observed = payload.get("observed_at")
        try:
            observed_at = datetime.fromisoformat(raw_observed)
            if observed_at.tzinfo is None:
                return unknown
            observed_at = observed_at.astimezone(UTC)
        except (TypeError, ValueError):
            return unknown
        now = datetime.now(UTC)
        if observed_at > now + timedelta(seconds=5) or now - observed_at > timedelta(seconds=60):
            return unknown
        model = payload.get("model")
        model_id = model.get("id") if isinstance(model, dict) else None
        account_fingerprint = payload.get("account_fingerprint")
        buckets = payload.get("quota")
        if (
            payload.get("agent_state") != "idle"
            or not isinstance(model_id, str)
            or not model_id.strip()
            or not isinstance(account_fingerprint, str)
            or len(account_fingerprint) != 64
            or any(char not in "0123456789abcdef" for char in account_fingerprint)
            or not isinstance(buckets, dict)
            or not isinstance(payload.get("session_id"), str)
            or not payload.get("session_id", "").strip()
            or len(payload.get("session_id", "")) > 256
            or (
                payload.get("conversation_id") is not None
                and payload.get("conversation_id") != payload.get("session_id")
            )
        ):
            return unknown
        family = "gemini" if "gemini" in model_id.lower() else None
        if family is None:
            return unknown
        relevant = {
            key: value for key, value in buckets.items() if key in {"gemini-5h", "gemini-weekly"}
        }
        if set(relevant) != {"gemini-5h", "gemini-weekly"}:
            return unknown
        remaining = []
        for bucket in relevant.values():
            if not isinstance(bucket, dict):
                return unknown
            fraction = bucket.get("remaining_fraction")
            reset_text = bucket.get("reset_time")
            reset_seconds = bucket.get("reset_in_seconds")
            if (
                not isinstance(fraction, (int, float))
                or isinstance(fraction, bool)
                or not 0 <= fraction <= 1
                or not isinstance(reset_text, str)
                or not isinstance(reset_seconds, (int, float))
                or reset_seconds < 0
            ):
                return unknown
            try:
                reset_at = datetime.fromisoformat(reset_text.replace("Z", "+00:00"))
            except ValueError:
                return unknown
            if reset_at.tzinfo is None:
                return unknown
            delta = (reset_at.astimezone(UTC) - observed_at).total_seconds()
            if abs(delta - float(reset_seconds)) > 60:
                return unknown
            remaining.append(float(fraction))
        return CapacityObservation(
            provider="antigravity",
            ordinary_usage_allowed=all(value > 0 for value in remaining),
            observed_at=observed_at,
            expires_at=observed_at + timedelta(seconds=60),
            source_signal=CapacitySignalSource.AGY_STATUSLINE,
            account_id=account_fingerprint,
            model=model_id,
            source_session_id=payload["session_id"],
            capacity_reset_at=min(
                datetime.fromisoformat(b["reset_time"].replace("Z", "+00:00")).astimezone(UTC)
                for b in relevant.values()
            ),
        )

    @classmethod
    def parse_print_usage_payload(
        cls,
        payload: object,
        observed_at: datetime | None = None,
        account_fingerprint: str | None = None,
        selected_model: str | None = None,
    ) -> CapacityObservation:
        observed = observed_at or datetime.now(UTC)
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=UTC)
        else:
            observed = observed.astimezone(UTC)
        unknown = CapacityObservation(
            provider="antigravity",
            ordinary_usage_allowed=None,
            observed_at=observed,
            expires_at=observed,
            source_signal=CapacitySignalSource.AGY_PRINT_USAGE,
        )
        if not isinstance(payload, dict):
            return unknown
        if payload.get("status") != "SUCCESS":
            return unknown

        # Positive proof of non-inferential execution is mandatory.
        # Absent or incomplete num_turns or usage data NEVER equates to zero consumption.
        if "num_turns" not in payload:
            return unknown
        num_turns = payload["num_turns"]
        if (
            num_turns is None
            or not isinstance(num_turns, int)
            or isinstance(num_turns, bool)
            or num_turns != 0
        ):
            return unknown

        if "usage" not in payload:
            return unknown
        usage_meta = payload["usage"]
        if not isinstance(usage_meta, dict):
            return unknown

        for req_key in ("total_tokens", "input_tokens", "output_tokens"):
            if req_key not in usage_meta:
                return unknown
            val = usage_meta[req_key]
            if val is None or not isinstance(val, int) or isinstance(val, bool) or val != 0:
                return unknown

        for opt_key in ("thinking_tokens", "cache_read_tokens"):
            if opt_key in usage_meta:
                opt_val = usage_meta[opt_key]
                if (
                    opt_val is None
                    or not isinstance(opt_val, int)
                    or isinstance(opt_val, bool)
                    or opt_val != 0
                ):
                    return unknown

        command = payload.get("command")
        if not isinstance(command, dict) or command.get("name") != "usage":
            return unknown
        cmd_data = command.get("data")
        if not isinstance(cmd_data, dict):
            return unknown
        groups = cmd_data.get("groups")
        if not isinstance(groups, list) or not groups:
            return unknown

        if (
            not isinstance(account_fingerprint, str)
            or len(account_fingerprint) != 64
            or any(c not in "0123456789abcdef" for c in account_fingerprint)
        ):
            return unknown

        target_model = selected_model or "Gemini Models"
        mapped_group_name = cls.map_model_to_quota_group(target_model)
        if mapped_group_name is None:
            return unknown

        matching_groups = [
            g
            for g in groups
            if isinstance(g, dict) and mapped_group_name.lower() in str(g.get("name", "")).lower()
        ]
        if len(matching_groups) != 1:
            return unknown
        gemini_group = matching_groups[0]

        buckets = gemini_group.get("buckets")
        if not isinstance(buckets, list) or not buckets:
            return unknown

        seen_bucket_ids = set()
        bucket_map = {}
        for b in buckets:
            if not isinstance(b, dict):
                return unknown
            b_id = b.get("id")
            if not isinstance(b_id, str) or not b_id.strip():
                return unknown
            if b_id in seen_bucket_ids:
                return unknown
            seen_bucket_ids.add(b_id)
            bucket_map[b_id] = b

        if not {"gemini-5h", "gemini-weekly"}.issubset(bucket_map.keys()):
            return unknown

        remaining_fractions = []
        reset_datetimes = []
        for bucket_id in ("gemini-5h", "gemini-weekly"):
            b = bucket_map[bucket_id]
            if "remaining_fraction" not in b:
                return unknown
            fraction = b.get("remaining_fraction")
            if (
                fraction is None
                or not isinstance(fraction, (int, float))
                or isinstance(fraction, bool)
                or not 0 <= fraction <= 1
            ):
                return unknown
            reset_text = b.get("reset_time")
            if not isinstance(reset_text, str) or not reset_text.strip():
                return unknown
            try:
                reset_at = datetime.fromisoformat(reset_text.replace("Z", "+00:00"))
            except ValueError:
                return unknown
            if reset_at.tzinfo is None:
                return unknown
            reset_utc = reset_at.astimezone(UTC)
            if reset_utc <= observed:
                return unknown
            reset_datetimes.append(reset_utc)
            remaining_fractions.append(float(fraction))

        model_name = (
            selected_model if selected_model else (gemini_group.get("name") or "Gemini Models")
        )
        allowed = all(f > 0 for f in remaining_fractions)
        return CapacityObservation(
            provider="antigravity",
            ordinary_usage_allowed=allowed,
            observed_at=observed,
            expires_at=observed + timedelta(seconds=60),
            source_signal=CapacitySignalSource.AGY_PRINT_USAGE,
            account_id=account_fingerprint,
            model=model_name,
            capacity_reset_at=min(reset_datetimes),
            quota_scope=mapped_group_name,
        )


class OpenRouterProviderAdapter(ProviderAdapterInterface):
    """Provider adapter for OpenRouter API."""

    def __init__(
        self,
        base_url: str = "https://openrouter.ai/api/v1",
        api_key_env: str = "OPENROUTER_API_KEY",
    ):
        self._base_url = base_url
        self._api_key_env = api_key_env

    @property
    def api_base_url(self) -> str:
        return self._base_url

    @property
    def api_key_env(self) -> str:
        return self._api_key_env

    async def check_auth_ready(self, timeout_seconds: float = 10.0) -> bool:
        del timeout_seconds
        return bool(os.environ.get(self._api_key_env, "").strip())

    async def diagnose_connection(self) -> ProviderConnectionDiagnostic:
        return await _diagnose_models_endpoint(
            self._base_url,
            self._api_key_env,
            timeout_seconds=PROVIDER_DIAGNOSTIC_TIMEOUT_SECONDS,
        )

    @property
    def provider_name(self) -> str:
        return "openrouter"

    @property
    def supports_read_only_capacity_observation(self) -> bool:
        return True

    @property
    def capacity_source_signal(self) -> CapacitySignalSource:
        return CapacitySignalSource.PROVIDER_READ_ONLY_CAPACITY

    @property
    def requires_account_identity_for_capacity(self) -> bool:
        return True

    @property
    def account_fingerprint(self) -> str | None:
        key = os.environ.get(self._api_key_env, "").strip()
        return hashlib.sha256(key.encode()).hexdigest() if key else None

    @property
    def supported_roles(self) -> set[str]:
        return {"implementer", "reviewer"}

    async def probe_availability(self, timeout_seconds: float = 30.0) -> bool:
        api_key = os.environ.get(self._api_key_env, "").strip()
        if not api_key:
            return False
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, timeout=timeout_seconds
            ) as client:
                res = await client.get(
                    "/models",
                    headers={"Authorization": f"Bearer {api_key}"},
                )
                return res.status_code == 200
        except Exception as exc:
            logger.debug(f"OpenRouter availability probe failed: {exc}")
            return False

    async def check_model_supported(
        self, model: str, effort: str | None = None, timeout_seconds: float = 10.0
    ) -> tuple[bool, str | None]:
        """Verify a model against OpenRouter's read-only catalog."""
        del effort
        key = os.environ.get(self._api_key_env, "").strip()
        if not key:
            return False, "PROVIDER_AUTH_UNAVAILABLE: provider credentials are not configured"
        try:
            async with httpx.AsyncClient(base_url=self._base_url, timeout=timeout_seconds) as client:
                response = await client.get(
                    "/models", headers={"Authorization": f"Bearer {key}"}
                )
            payload = response.json() if response.status_code == 200 else {}
            rows = payload.get("data") if isinstance(payload, dict) else None
            observed = {
                str(row.get("id", "")).strip().lower()
                for row in rows or []
                if isinstance(row, dict) and row.get("id")
            }
            selected = self._catalog_model_id(model)
            if selected not in observed:
                return False, f"MODEL_ABSENT_FROM_ACCOUNT: model '{model}' was not observed"
            return True, None
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            return False, "CAPABILITY_DISCOVERY_UNAVAILABLE: OpenRouter model catalog could not be read"


    @staticmethod
    def _catalog_model_id(selected_model: str) -> str:
        """Normalize a canonical OpenCode model id to OpenRouter's native catalog id."""
        normalized = selected_model.strip().lower()
        return normalized[len("openrouter/") :] if normalized.startswith("openrouter/") else normalized

    @staticmethod
    def _parse_catalog_pricing(row: dict[str, Any]) -> tuple[Decimal, Decimal, Decimal] | None:
        """Extract verified prompt, completion, and per-request USD prices from a catalog row."""
        pricing = row.get("pricing")
        if not isinstance(pricing, dict):
            return None
        raw_prompt = pricing.get("prompt")
        raw_completion = pricing.get("completion")
        raw_request = pricing.get("request", "0")
        if raw_prompt is None or raw_completion is None:
            return None
        try:
            prompt_price = Decimal(str(raw_prompt))
            output_price = Decimal(str(raw_completion))
            request_price = Decimal(str(raw_request if raw_request is not None else "0"))
        except (InvalidOperation, ValueError, TypeError):
            return None
        if any(not val.is_finite() or val < 0 for val in (prompt_price, output_price, request_price)):
            return None
        return prompt_price, output_price, request_price

    async def read_capacity_observation(
        self, timeout_seconds: float = 10.0, selected_model: str | None = None
    ) -> CapacityObservation:
        """Read key budget and model catalog without making an inference request.

        Budget metadata establishes only that the key reports spendable budget for
        ordinary requests. It does not establish that inference will succeed.
        """
        observed_at = datetime.now(UTC)
        model = selected_model.strip().lower() if selected_model else None
        catalog_model = self._catalog_model_id(model) if model else None
        account = self.account_fingerprint
        unknown = CapacityObservation(
            provider=self.provider_name,
            ordinary_usage_allowed=None,
            observed_at=observed_at,
            expires_at=observed_at,
            source_signal=self.capacity_source_signal,
            account_id=account,
            model=model,
            quota_scope="openrouter_api_key_effective_budget",
        )
        key = os.environ.get(self._api_key_env, "").strip()
        parsed = urlparse(self._base_url)
        if (
            not key
            or not model
            or not catalog_model
            or parsed.scheme != "https"
            or parsed.hostname != "openrouter.ai"
            or parsed.port not in (None, 443)
            or parsed.path not in ("", "/api/v1")
            or parsed.username is not None
            or parsed.password is not None
        ):
            return unknown
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, timeout=timeout_seconds, follow_redirects=False
            ) as client:
                headers = {"Authorization": f"Bearer {key}"}
                key_response = await client.get("/key", headers=headers)
                if key_response.status_code != 200:
                    return unknown
                key_data = key_response.json().get("data")
                if not isinstance(key_data, dict):
                    return unknown
                catalog_response = await client.get("/models", headers=headers)
                if catalog_response.status_code != 200:
                    return unknown
                rows = catalog_response.json().get("data")
                if not isinstance(rows, list):
                    return unknown
                matched_row = next(
                    (
                        row
                        for row in rows
                        if isinstance(row, dict)
                        and isinstance(row.get("id"), str)
                        and row["id"].strip().lower() == catalog_model
                    ),
                    None,
                )
                if matched_row is None:
                    return unknown

                # Prefer the server-computed effective budget. A per-key numeric
                # limit_remaining is accepted when supplied; when an unlimited key
                # returns null for both, fall back to account credits (/credits).
                effective = key_data.get("effective_budget")
                raw_remaining = (
                    effective.get("remaining_usd")
                    if isinstance(effective, dict)
                    else key_data.get("limit_remaining")
                )
                quota_scope = "openrouter_api_key_effective_budget"
                remaining: Decimal | None = None
                if raw_remaining is None:
                    quota_scope = "openrouter_account_credits_unavailable"
                    try:
                        credits_response = await client.get("/credits", headers=headers)
                        if credits_response.status_code == 200:
                            credits_data = credits_response.json().get("data")
                            if isinstance(credits_data, dict):
                                raw_total = credits_data.get("total_credits")
                                raw_usage = credits_data.get("total_usage", 0)
                                if raw_total is not None and raw_usage is not None:
                                    parsed_remaining = Decimal(str(raw_total)) - Decimal(str(raw_usage))
                                    if parsed_remaining.is_finite() and parsed_remaining >= 0:
                                        remaining = parsed_remaining
                                        quota_scope = "openrouter_account_credits"
                    except (httpx.HTTPError, InvalidOperation, ValueError, TypeError):
                        remaining = None
                else:
                    try:
                        parsed_remaining = Decimal(str(raw_remaining))
                        if parsed_remaining.is_finite() and parsed_remaining >= 0:
                            remaining = parsed_remaining
                    except (InvalidOperation, ValueError, TypeError):
                        return unknown
                    if remaining is None:
                        return unknown
                parsed_pricing = self._parse_catalog_pricing(matched_row)
                return CapacityObservation(
                    provider=self.provider_name,
                    ordinary_usage_allowed=True,
                    observed_at=observed_at,
                    expires_at=observed_at + timedelta(seconds=60),
                    source_signal=self.capacity_source_signal,
                    account_id=account,
                    model=model,
                    quota_scope=quota_scope,
                    available_budget_usd=remaining,
                    prompt_price_per_token=parsed_pricing[0] if parsed_pricing else None,
                    output_price_per_token=parsed_pricing[1] if parsed_pricing else None,
                    additional_cost_per_request=parsed_pricing[2] if parsed_pricing else None,
                    pricing_source="openrouter_catalog_api" if parsed_pricing else None,
                )
        except (httpx.HTTPError, ValueError, TypeError):
            return unknown


class DeepSeekProviderAdapter(ProviderAdapterInterface):
    """Provider adapter for DeepSeek API."""

    def __init__(
        self,
        base_url: str = "https://api.deepseek.com",
        api_key_env: str = "DEEPSEEK_API_KEY",
    ):
        self._base_url = base_url
        self._api_key_env = api_key_env

    @property
    def api_base_url(self) -> str:
        endpoint = self._base_url.rstrip("/")
        if urlparse(endpoint).path.rstrip("/").endswith("/v1"):
            return endpoint
        return f"{endpoint}/v1"

    @property
    def api_key_env(self) -> str:
        return self._api_key_env

    async def check_auth_ready(self, timeout_seconds: float = 10.0) -> bool:
        del timeout_seconds
        return bool(os.environ.get(self._api_key_env, "").strip())

    async def diagnose_connection(self) -> ProviderConnectionDiagnostic:
        if not self._direct_endpoint_valid():
            return ProviderConnectionDiagnostic(
                status="unavailable",
                latency_ms=None,
                code="diagnostic_endpoint_unsupported",
                detail="A safe connection check is not available for this provider endpoint.",
            )
        return await _diagnose_models_endpoint(
            self._base_url,
            self._api_key_env,
            timeout_seconds=PROVIDER_DIAGNOSTIC_TIMEOUT_SECONDS,
        )

    @property
    def provider_name(self) -> str:
        return "deepseek"

    @staticmethod
    def _catalog_model_id(selected_model: str) -> str:
        """Translate Mini me's canonical namespaced id to DeepSeek's API id."""
        normalized = selected_model.strip().lower()
        return normalized.removeprefix("deepseek/")

    @property
    def supported_roles(self) -> set[str]:
        return {"reviewer"}

    @property
    def supports_read_only_capacity_observation(self) -> bool:
        return True

    @property
    def capacity_source_signal(self) -> CapacitySignalSource:
        return CapacitySignalSource.DEEPSEEK_ACCOUNT_BALANCE

    @property
    def valid_capacity_source_signals(self) -> set[CapacitySignalSource]:
        return {CapacitySignalSource.DEEPSEEK_ACCOUNT_BALANCE}

    @property
    def requires_account_identity_for_capacity(self) -> bool:
        return True

    def _api_key(self) -> str:
        return os.environ.get(self._api_key_env, "").strip()

    @property
    def authenticated_api_key(self) -> str | None:
        """Return the configured direct-account key for an in-process request only."""
        key = self._api_key()
        return key or None

    def _direct_endpoint_valid(self) -> bool:
        parsed = urlparse(self._base_url)
        return (
            parsed.scheme == "https"
            and parsed.hostname == "api.deepseek.com"
            and parsed.port in (None, 443)
            and parsed.path in ("", "/")
            and parsed.username is None
            and parsed.password is None
        )

    @property
    def account_fingerprint(self) -> str | None:
        key = self._api_key()
        return hashlib.sha256(key.encode()).hexdigest() if key else None

    async def discover_account_capabilities(self, timeout_seconds: float = 10.0) -> dict[str, Any]:
        """Read the authenticated model catalog; this endpoint does not create model output."""
        key = self._api_key()
        if not key or not self._direct_endpoint_valid():
            return {}
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, timeout=timeout_seconds
            ) as client:
                response = await client.get("/models", headers={"Authorization": f"Bearer {key}"})
            if response.status_code != 200:
                return {}
            data = response.json().get("data")
            if not isinstance(data, list):
                return {}
            models: set[str] = set()
            efforts: dict[str, set[str]] = {}
            for item in data:
                if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                    continue
                model = item["id"].strip().lower()
                if not model:
                    continue
                models.add(model)
                effort_payload = item.get("effort")
                if "effort" in item:
                    efforts[model] = set()
                levels = (
                    effort_payload.get("supported_levels")
                    if isinstance(effort_payload, dict)
                    else None
                )
                if isinstance(levels, list) and all(
                    isinstance(level, str) and level.strip() for level in levels
                ):
                    efforts[model] = {level.strip().lower() for level in levels}
            return {
                "provider": self.provider_name,
                "account_fingerprint": self.account_fingerprint,
                "models": models,
                "supported_efforts": efforts,
            }
        except (httpx.HTTPError, ValueError, TypeError):
            return {}

    async def check_model_supported(
        self, model: str, effort: str | None = None, timeout_seconds: float = 10.0
    ) -> tuple[bool, str | None]:
        catalog = await self.discover_account_capabilities(timeout_seconds)
        if not catalog or not catalog.get("account_fingerprint"):
            return False, "DeepSeek authenticated model catalog is unavailable."
        canonical_model = self._catalog_model_id(model)
        if canonical_model not in catalog["models"]:
            return (
                False,
                f"Model '{model}' is absent from the authenticated DeepSeek account catalog.",
            )
        supported_efforts = catalog.get("supported_efforts", {}).get(canonical_model)
        # DeepSeek's authenticated /models response currently publishes model
        # identities but not effort tiers. OpenCode routes the selected model
        # and does not send this orchestration hint to the provider, so an
        # absent effort catalog must not turn an observed model into a false
        # capability failure. If tiers are explicitly advertised, enforce them.
        if supported_efforts is None:
            return True, None
        if effort is None:
            # OpenCode's orchestration preflight validates the routed model but
            # does not pass the profile's reasoning hint to this adapter.
            return True, None
        if not isinstance(effort, str) or not effort.strip() or not supported_efforts:
            return (
                False,
                "DeepSeek account catalog does not expose model-specific effort capability.",
            )
        if effort.strip().lower() not in supported_efforts:
            return False, f"Effort '{effort}' is not supported by DeepSeek model '{model}'."
        return True, None

    async def read_capacity_observation(
        self, timeout_seconds: float = 10.0, selected_model: str | None = None
    ) -> CapacityObservation:
        """Read DeepSeek's documented GET /user/balance endpoint, never a generation endpoint."""
        observed_at = datetime.now(UTC)
        expires_at = observed_at + timedelta(seconds=60)
        model = selected_model.strip().lower() if selected_model else None
        unknown = CapacityObservation(
            provider=self.provider_name,
            ordinary_usage_allowed=None,
            observed_at=observed_at,
            expires_at=observed_at,
            source_signal=self.capacity_source_signal,
            account_id=self.account_fingerprint,
            model=model,
            quota_scope="deepseek_direct_account_balance",
        )
        key = self._api_key()
        if not key or not model or not self._direct_endpoint_valid():
            return unknown
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, timeout=timeout_seconds
            ) as client:
                response = await client.get(
                    "/user/balance", headers={"Authorization": f"Bearer {key}"}
                )
            if response.status_code != 200:
                return unknown
            payload = response.json()
            balances = payload.get("balance_infos")
            if (
                not isinstance(balances, list)
                or not balances
                or not isinstance(payload.get("is_available"), bool)
            ):
                return unknown
            currencies = {row.get("currency") for row in balances if isinstance(row, dict)}
            if not currencies or not currencies <= {"USD", "CNY"}:
                return unknown
            # Preserve DeepSeek's documented sufficient-balance boolean. Amounts are
            # validated as non-negative decimal strings, but never used as spend permission.
            from decimal import Decimal, InvalidOperation

            for row in balances:
                if not isinstance(row, dict):
                    return unknown
                try:
                    if Decimal(str(row["total_balance"])) < 0:
                        return unknown
                except (KeyError, InvalidOperation, ValueError):
                    return unknown
            usd_balances = [
                row for row in balances if isinstance(row, dict) and row.get("currency") == "USD"
            ]
            available_usd = None
            if len(usd_balances) == 1:
                try:
                    available_usd = Decimal(str(usd_balances[0]["total_balance"]))
                except (KeyError, InvalidOperation, ValueError):
                    return unknown
                if not available_usd.is_finite() or available_usd < 0:
                    return unknown
            return CapacityObservation(
                provider=self.provider_name,
                ordinary_usage_allowed=payload["is_available"],
                observed_at=observed_at,
                expires_at=expires_at,
                source_signal=self.capacity_source_signal,
                account_id=self.account_fingerprint,
                model=model,
                quota_scope="deepseek_direct_account_balance",
                available_budget_usd=available_usd,
            )
        except (httpx.HTTPError, ValueError, TypeError):
            return unknown

    async def probe_availability(self, timeout_seconds: float = 30.0) -> bool:
        api_key = os.environ.get(self._api_key_env, "").strip()
        if not api_key or not self._direct_endpoint_valid():
            return False
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, timeout=timeout_seconds
            ) as client:
                res = await client.get(
                    "/models",
                    headers={"Authorization": f"Bearer {api_key}"},
                )
                return res.status_code == 200
        except Exception as exc:
            logger.debug(f"DeepSeek availability probe failed: {exc}")
            return False


class FakeProviderAdapter(ProviderAdapterInterface):
    """Test-only provider double. Never selected by the operational adapter registry."""

    def __init__(
        self,
        name: str = "fake-provider",
        supported_roles: set[str] | None = None,
        available: bool = True,
    ):
        self._name = name
        self._supported_roles = supported_roles or {"implementer", "reviewer"}
        self.available = available
        self.probe_call_count = 0

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def supported_roles(self) -> set[str]:
        return self._supported_roles

    @property
    def probe_verifies_capacity(self) -> bool:
        # Test/future double: `available=True` simulates verified capacity recovery.
        return True

    async def probe_availability(self, timeout_seconds: float = 30.0) -> bool:
        self.probe_call_count += 1
        return self.available

    async def check_model_supported(
        self, model: str, effort: str | None = None, timeout_seconds: float = 10.0
    ) -> tuple[bool, str | None]:
        """Explicit deterministic capability behavior for test-only adapter doubles."""
        del model, effort, timeout_seconds
        return True, None


class OpenAICompatibleProviderAdapter(ProviderAdapterInterface):
    """Expose a configured OpenAI-compatible route without coupling the harness."""

    def __init__(self, provider_name: str, base_url: str, api_key_env: str | None = None):
        self._provider_name = provider_name
        self._base_url = base_url
        self._api_key_env = api_key_env

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def supported_roles(self) -> set[str]:
        return {"thinking", "execution", "independent_review"}

    @property
    def api_base_url(self) -> str:
        return self._base_url

    @property
    def api_key_env(self) -> str | None:
        return self._api_key_env

    @property
    def supports_read_only_capacity_observation(self) -> bool:
        return True

    @property
    def capacity_source_signal(self) -> CapacitySignalSource:
        return CapacitySignalSource.UNKNOWN

    async def check_auth_ready(self, timeout_seconds: float = 10.0) -> bool:
        del timeout_seconds
        return not self._api_key_env or bool(os.environ.get(self._api_key_env, "").strip())

    async def check_cli_present(self) -> bool:
        return True

    async def check_model_supported(
        self, model: str, effort: str | None = None, timeout_seconds: float = 10.0
    ) -> tuple[bool, str | None]:
        """Verify the selected model through a read-only provider catalog request."""
        del effort
        if not await self.check_auth_ready(timeout_seconds):
            return False, "PROVIDER_AUTH_UNAVAILABLE: provider credentials are not configured"
        try:
            headers = {}
            if self._api_key_env:
                headers["Authorization"] = f"Bearer {os.environ[self._api_key_env]}"
            async with httpx.AsyncClient(base_url=self._base_url, timeout=timeout_seconds) as client:
                response = await client.get("/models", headers=headers)
            payload = response.json() if response.status_code == 200 else {}
            models = payload.get("data") if isinstance(payload, dict) else None
            ids = {
                str(item.get("id", "")).strip().lower()
                for item in models or []
                if isinstance(item, dict) and item.get("id")
            }
            selected = model.strip().lower()
            if selected not in ids and selected.rsplit("/", 1)[-1] not in ids:
                return False, f"MODEL_ABSENT_FROM_ACCOUNT: model '{model}' was not observed"
            return True, None
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            return False, "CAPABILITY_DISCOVERY_UNAVAILABLE: provider model catalog could not be read"

    async def probe_availability(self, timeout_seconds: float = 30.0) -> bool:
        return await self.check_auth_ready(timeout_seconds)

    async def read_capacity_observation(
        self, timeout_seconds: float = 15.0, selected_model: str | None = None
    ) -> CapacityObservation:
        del timeout_seconds
        observed_at = datetime.now(UTC)
        account_fingerprint = (
            hashlib.sha256(os.environ[self._api_key_env].encode()).hexdigest()
            if self._api_key_env and os.environ.get(self._api_key_env)
            else None
        )
        return CapacityObservation(
            provider=self._provider_name,
            ordinary_usage_allowed=True,
            observed_at=observed_at,
            expires_at=observed_at + timedelta(seconds=60),
            source_signal=CapacitySignalSource.UNKNOWN,
            account_id=account_fingerprint,
            model=selected_model or self._provider_name,
            quota_scope="local-endpoint",
        )


class OpenCodeProviderAdapter(ProviderAdapterInterface):
    """Provider adapter for the OpenCode CLI harness (F9).

    OpenCode is a wildcard CLI that fronts external API models. Its ``opencode
    models`` command lists the real identities it can dispatch, each already
    namespaced by transport: ``deepseek/*`` (direct DeepSeek API), ``openrouter/*``
    (via OpenRouter), and ``opencode/*`` (native free models). Discovery here is
    read-only and does not infer tokens.
    """

    def __init__(self, executable: str = "opencode"):
        self._executable = executable
        self._cached_capabilities: dict[str, Any] | None = None
        self._capabilities_expires_at: datetime | None = None

    @property
    def provider_name(self) -> str:
        return "opencode"

    @property
    def supported_roles(self) -> set[str]:
        return {"thinking", "execution", "independent_review"}

    async def check_cli_present(self) -> bool:
        return shutil.which(self._executable) is not None

    async def probe_availability(self, timeout_seconds: float = 30.0) -> bool:
        resolved = shutil.which(self._executable)
        if not resolved:
            return False
        try:
            proc = await asyncio.create_subprocess_exec(
                resolved,
                "--version",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
            return proc.returncode == 0 and bool((stdout + stderr).strip())
        except (OSError, asyncio.TimeoutError):
            return False

    @staticmethod
    def _route_for(model_id: str) -> str:
        """Classify an OpenCode model identity by its transport namespace."""
        norm = model_id.strip().lower()
        if norm.startswith("deepseek/"):
            return "deepseek_direct"
        if norm.startswith("openrouter/"):
            return "openrouter"
        if norm.startswith("opencode/"):
            return "opencode_native"
        return "unknown"

    @staticmethod
    def _get_configured_providers(environment: Mapping[str, str] | None = None) -> set[str]:
        """Discover which upstream providers have configured credentials/access."""
        configured: set[str] = set()

        home = Path.home()
        candidate_paths = [
            Path(os.environ.get("XDG_DATA_HOME", home / ".local/share")) / "opencode" / "auth.json",
            home / ".local" / "share" / "opencode" / "auth.json",
            Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "opencode" / "auth.json",
            home / ".config" / "opencode" / "auth.json",
        ]
        for p in candidate_paths:
            if p.is_file():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        for k in data.keys():
                            configured.add(k.strip().lower())
                except Exception:
                    pass

        config_paths = [
            Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
            / "opencode"
            / "opencode.json",
            home / ".config" / "opencode" / "opencode.json",
        ]
        for cp in config_paths:
            if cp.is_file():
                try:
                    data = json.loads(cp.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and "provider" in data:
                        providers = data["provider"]
                        if isinstance(providers, dict):
                            for k in providers.keys():
                                configured.add(k.strip().lower())
                except Exception:
                    pass

        effective_env = environment if environment is not None else os.environ
        env_map = {
            "openrouter": ["OPENROUTER_API_KEY", "OPENROUTER_KEY"],
            "deepseek": ["DEEPSEEK_API_KEY"],
            "anthropic": ["ANTHROPIC_API_KEY"],
            "openai": ["OPENAI_API_KEY"],
            "google": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
            "opencode": ["OPENCODE_API_KEY"],
        }
        for prov, vars_list in env_map.items():
            if any(effective_env.get(v, "").strip() for v in vars_list):
                configured.add(prov)

        return configured

    async def discover_account_capabilities(
        self,
        timeout_seconds: float = 10.0,
        *,
        worktree: str | Path | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """List real OpenCode models via ``opencode models`` (0 inference tokens).

        Filters models to only expose providers with configured credentials,
        omitting unconfigured providers and native models without active access.
        """
        now = datetime.now(UTC)
        if self._cached_capabilities and self._capabilities_expires_at:
            if now < self._capabilities_expires_at:
                return self._cached_capabilities
        resolved = shutil.which(self._executable)
        if not resolved:
            return {}
        try:
            proc = await asyncio.create_subprocess_exec(
                resolved,
                "models",
                cwd=str(worktree) if worktree is not None else None,
                env=dict(environment) if environment is not None else None,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
            if proc.returncode != 0:
                return {}
            out_str = stdout.decode("utf-8", errors="replace")
            models: dict[str, list[str] | None] = {}
            model_routes: dict[str, str] = {}
            configured_providers = self._get_configured_providers(environment)

            for line in out_str.splitlines():
                slug = line.strip().lower()
                if not slug or " " in slug:
                    continue
                namespace = slug.split("/", 1)[0]
                if namespace not in configured_providers:
                    continue
                models[slug] = None
                model_routes[slug] = self._route_for(slug)

            caps: dict[str, Any] = {"models": models, "model_routes": model_routes}
            self._cached_capabilities = caps
            self._capabilities_expires_at = now + timedelta(seconds=600)
            return caps
        except (OSError, asyncio.TimeoutError):
            return {}

    async def check_model_supported(
        self,
        model: str,
        effort: str | None = None,
        timeout_seconds: float = 10.0,
        *,
        worktree: str | Path | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> tuple[bool, str | None]:
        caps = await self.discover_account_capabilities(
            timeout_seconds=timeout_seconds,
            worktree=worktree,
            environment=environment,
        )
        models = caps.get("models", {})
        if not models:
            if not await self.check_cli_present():
                return False, "EXECUTABLE_MISSING: OpenCode executable not found"
            return (
                False,
                "CAPABILITY_DISCOVERY_UNAVAILABLE: Unable to discover models from OpenCode CLI",
            )
        norm_model = model.strip().lower()
        if norm_model not in models:
            return (
                False,
                f"Model '{model}' is absent from the OpenCode model catalog.",
            )
        return True, None


# Global registry for pluggable provider adapters
_ADAPTER_REGISTRY: dict[str, ProviderAdapterInterface] = {}


def register_provider_adapter(adapter: ProviderAdapterInterface) -> None:
    """Register or override a provider adapter."""
    if isinstance(adapter, FakeProviderAdapter) and "pytest" not in sys.modules:
        raise RuntimeError("FakeProviderAdapter is restricted to test processes.")
    _ADAPTER_REGISTRY[adapter.provider_name] = adapter


def get_provider_adapter(
    provider: str, config: AppConfig | None = None
) -> ProviderAdapterInterface:
    """Get the registered provider adapter or construct a default instance."""
    if provider in _ADAPTER_REGISTRY:
        adapter = _ADAPTER_REGISTRY[provider]
        if isinstance(adapter, FakeProviderAdapter) and "pytest" not in sys.modules:
            raise RuntimeError("FakeProviderAdapter is restricted to test processes.")
        return adapter

    app_config = config or load_config()
    p_config = app_config.providers.get(provider)

    if provider == "codex":
        cmd = p_config.command if p_config and p_config.command else "codex"
        adapter = CodexProviderAdapter(executable=cmd)
    elif provider == "antigravity":
        cmd = p_config.command if p_config and p_config.command else "agy"
        adapter = AntigravityProviderAdapter(executable=cmd)
    elif provider == "openrouter":
        url = (
            p_config.base_url
            if p_config and p_config.base_url
            else (
                getattr(getattr(app_config, "openrouter", None), "base_url", None)
                or "https://openrouter.ai/api/v1"
            )
        )
        key_env = (
            p_config.api_key_env
            if p_config and p_config.api_key_env
            else (
                getattr(getattr(app_config, "openrouter", None), "api_key_env", None)
                or "OPENROUTER_API_KEY"
            )
        )
        adapter = OpenRouterProviderAdapter(base_url=url, api_key_env=key_env)
    elif provider == "deepseek":
        url = p_config.base_url if p_config and p_config.base_url else "https://api.deepseek.com"
        key_env = p_config.api_key_env if p_config and p_config.api_key_env else "DEEPSEEK_API_KEY"
        adapter = DeepSeekProviderAdapter(base_url=url, api_key_env=key_env)
    elif provider == "opencode":
        cmd = p_config.command if p_config and p_config.command else "opencode"
        adapter = OpenCodeProviderAdapter(executable=cmd)
    elif p_config and p_config.type == "openai-compatible" and p_config.base_url:
        adapter = OpenAICompatibleProviderAdapter(
            provider_name=provider,
            base_url=p_config.base_url,
            api_key_env=p_config.api_key_env,
        )
    else:
        raise ValueError(
            f"No operational provider adapter registered for unknown provider '{provider}'."
        )

    _ADAPTER_REGISTRY[provider] = adapter
    return adapter
