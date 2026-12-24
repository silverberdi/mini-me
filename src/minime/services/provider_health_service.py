from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from minime.adapters.provider_adapter import CapacityObservation, get_provider_adapter
from minime.config import ProbeConfig, load_config, probe_configs_from_app_config
from minime.domain.enums import (
    PRIMARY_PROVIDERS,
    READ_ONLY_REVIEW_PROVIDERS,
    CapacitySignalSource,
    EventType,
    ProviderHealthStatus,
    ProviderResultClass,
)
from minime.domain.interfaces import PersistenceUnitOfWork
from minime.domain.models import (
    CapacityWindow,
    Event,
    NormalizedProviderResult,
    OpenRouterPricingSnapshot,
    ProviderHealth,
    utc_now,
)

logger = logging.getLogger(__name__)
CAPACITY_OBSERVATION_TTL = timedelta(seconds=60)


class ProviderHealthService:
    """Manages primary and generic provider health, exhaustion windows, and probe verification."""

    def __init__(
        self,
        uow: PersistenceUnitOfWork,
        failure_threshold: int = 3,
        probe_config: ProbeConfig | None = None,
        probe_configs: dict[str, ProbeConfig] | None = None,
    ):
        self.uow = uow
        self.failure_threshold = failure_threshold
        self.probe_config = probe_config
        self.probe_configs = self._resolve_probe_configs(probe_config, probe_configs)
        self._probe_locks: dict[str, asyncio.Lock] = {}
        self._issued_capacity_evidence: dict[str, str] = {}

    @staticmethod
    def _resolve_probe_configs(
        probe_config: ProbeConfig | None,
        probe_configs: dict[str, ProbeConfig] | None,
    ) -> dict[str, ProbeConfig]:
        """Resolve per-provider probe policies.

        An explicit ``probe_configs`` wins outright. An explicit process-wide
        ``probe_config`` suppresses app-config auto-wiring (embedded callers/tests
        own their probe policy). Otherwise, derive per-provider policies from the
        operator's app config so YAML ``probe:`` blocks actually govern runtime.
        """
        if probe_configs is not None:
            return probe_configs
        if probe_config is not None:
            return {}
        try:
            return probe_configs_from_app_config(load_config())
        except Exception:
            logger.warning(
                "Failed to derive probe configs from app config; using defaults.",
                exc_info=True,
            )
            return {}

    def _validate_primary(self, provider: str) -> None:
        # Generic providers are permitted as long as they are non-empty strings
        if not provider or not isinstance(provider, str):
            raise ValueError(f"Invalid provider '{provider}'. Must be a non-empty string.")

    def get_health(self, provider: str) -> ProviderHealth:
        """Get or initialize health record for a provider."""
        self._validate_primary(provider)
        health = self.uow.provider_health.get_by_provider(provider)
        if not health:
            health = ProviderHealth(
                health_id=f"ph-{provider}",
                provider=provider,
                status=ProviderHealthStatus.UNKNOWN,
                consecutive_failures=0,
                updated_at=utc_now(),
            )
            self.uow.provider_health.save(health)
            try:
                self.uow.commit()
            except IntegrityError:
                # Two independent project workers may discover the same
                # provider concurrently.  The provider row is global, so the
                # losing initializer must reuse the durable winner instead of
                # poisoning its session and failing the project stage.
                session = getattr(self.uow, "session", None)
                if session is None or not hasattr(session, "rollback"):
                    raise
                session.rollback()
                health = self.uow.provider_health.get_by_provider(provider)
                if health is None:
                    raise
        return health

    def get_existing_health(self, provider: str) -> ProviderHealth | None:
        """Return existing authoritative health, or None when no record exists.

        Unlike ``get_health``, this never synthesizes a record: a provider with no
        persisted health row yields ``None`` (UNKNOWN truth), so callers can fail
        closed instead of treating absence as AVAILABLE.
        """
        self._validate_primary(provider)
        return self.uow.provider_health.get_by_provider(provider)

    def has_fresh_capacity_evidence(
        self,
        provider: str,
        now: datetime | None = None,
        *,
        model: str | None = None,
        account_fingerprint: str | None = None,
        quota_scope: str | None = None,
    ) -> bool:
        """Require fresh adapter-acquired evidence, optionally bound to a stage tuple."""
        self._validate_primary(provider)
        current = now or utc_now()
        adapter = get_provider_adapter(provider)
        valid_sources = {
            s.value
            for s in getattr(
                adapter,
                "valid_capacity_source_signals",
                {getattr(adapter, "capacity_source_signal", CapacitySignalSource.UNKNOWN)},
            )
        }
        observations = []
        for event in self.uow.events.list_events(limit=500):
            if event.event_type != EventType.PROVIDER_CAPACITY_OBSERVED:
                continue
            payload = event.payload or {}
            if payload.get("provider") != provider:
                continue
            observations.append((event, payload))
        if observations:
            event, payload = max(observations, key=lambda row: row[0].timestamp)
            if payload.get("source") not in valid_sources:
                return False
            try:
                observed_at = datetime.fromisoformat(payload.get("observed_at", ""))
                expires_at = datetime.fromisoformat(payload.get("expires_at", ""))
                if observed_at.tzinfo is None or expires_at.tzinfo is None:
                    return False
                observed_at = observed_at.astimezone(UTC)
                expires_at = expires_at.astimezone(UTC)
            except (TypeError, ValueError):
                return False
            fingerprint = payload.get("account_fingerprint")
            invocation_id = payload.get("source_invocation_id")
            expected_digest = self._issued_capacity_evidence.get(invocation_id)
            payload_digest = hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            if (
                not expected_digest
                or payload_digest != expected_digest
                or not isinstance(payload.get("model"), str)
                or not payload["model"].strip()
                or not isinstance(fingerprint, str)
                or len(fingerprint) != 64
                or any(char not in "0123456789abcdef" for char in fingerprint)
                or not isinstance(payload.get("quota_scope"), str)
                or not payload["quota_scope"].strip()
                or observed_at > current + timedelta(seconds=5)
                or current - observed_at > CAPACITY_OBSERVATION_TTL
                or expires_at <= current
                or (model and payload["model"].strip().lower() != model.strip().lower())
                or (account_fingerprint and fingerprint != account_fingerprint)
                or (quota_scope and payload["quota_scope"] != quota_scope)
            ):
                return False
            return payload.get("state") in {"AVAILABLE", "EXHAUSTED"}
        if model is not None or account_fingerprint is not None or quota_scope is not None:
            return False
        # A real successful execution is also a provider-owned capacity observation.
        # It is accepted only while the existing health record's success timestamp
        # remains inside the same short freshness window.
        health = self.get_existing_health(provider)
        if (
            health is None
            or health.status != ProviderHealthStatus.AVAILABLE
            or health.last_result_class != ProviderResultClass.SUCCESS
            or health.last_success_at is None
        ):
            return False
        observed_at = health.last_success_at
        if observed_at.tzinfo is None:
            observed_at = observed_at.replace(tzinfo=UTC)
        return current - CAPACITY_OBSERVATION_TTL <= observed_at <= current + timedelta(seconds=5)

    def get_admission_health(self, provider: str) -> ProviderHealth | None:
        """Return health for an admission decision, demoting unproven/stale AVAILABLE to UNKNOWN."""
        health = self.get_existing_health(provider)
        if health is None:
            return ProviderHealth(
                health_id=f"ph-{provider}",
                provider=provider,
                status=ProviderHealthStatus.UNKNOWN,
                updated_at=utc_now(),
            )
        if (
            health is not None
            and health.status == ProviderHealthStatus.AVAILABLE
            and not self.has_fresh_capacity_evidence(provider)
        ):
            return health.model_copy(
                update={
                    "status": ProviderHealthStatus.UNKNOWN,
                    "last_error_summary": "Provider capacity evidence is absent or expired.",
                }
            )
        return health

    def record_capacity_observation(
        self, provider: str, observation: CapacityObservation | None
    ) -> bool:
        """Persist no caller-supplied positive evidence; this API can only record UNKNOWN."""
        del observation
        return self._persist_capacity_observation(provider, None, acquisition_id=None)

    def _persist_capacity_observation(
        self,
        provider: str,
        observation: CapacityObservation | None,
        *,
        acquisition_id: str | None,
        selected_model: str | None = None,
        project_id: str | None = None,
    ) -> bool:
        """Persist evidence only after this service acquired it from the registered adapter."""
        self._validate_primary(provider)
        # Initialize/read the authoritative row before taking the observation
        # persistence timestamp. On a new PostgreSQL row, ``get_health`` may
        # create a slightly newer UNKNOWN row; capturing ``now`` first would
        # make the first valid observation look like a stale writer and be lost.
        health = self.get_health(provider)
        now = utc_now()
        adapter = get_provider_adapter(provider)
        valid_sources = getattr(
            adapter,
            "valid_capacity_source_signals",
            {getattr(adapter, "capacity_source_signal", CapacitySignalSource.UNKNOWN)},
        )
        valid = bool(
            observation
            and acquisition_id
            and observation.provider == provider
            and getattr(adapter, "supports_read_only_capacity_observation", False)
            and observation.source_signal in valid_sources
            and isinstance(observation.model, str)
            and bool(observation.model.strip())
            and isinstance(observation.quota_scope, str)
            and bool(observation.quota_scope.strip())
            and (
                selected_model is None
                or observation.model.strip().lower() == selected_model.strip().lower()
            )
            and (
                not getattr(adapter, "requires_account_identity_for_capacity", False)
                or (
                    isinstance(observation.account_id, str)
                    and bool(observation.account_id.strip())
                    and (
                        provider != "antigravity"
                        or (
                            len(observation.account_id) == 64
                            and all(c in "0123456789abcdef" for c in observation.account_id)
                        )
                    )
                )
            )
            and observation.ordinary_usage_allowed in (True, False)
            and observation.observed_at.tzinfo is not None
            and observation.expires_at.tzinfo is not None
            and observation.observed_at <= now + timedelta(seconds=5)
            and (now - observation.observed_at) <= CAPACITY_OBSERVATION_TTL
            and observation.expires_at > now
            and observation.expires_at - observation.observed_at <= CAPACITY_OBSERVATION_TTL
            and (
                observation.capacity_reset_at is None
                or (
                    observation.capacity_reset_at.tzinfo is not None
                    and observation.capacity_reset_at > observation.observed_at
                )
            )
        )
        state = (
            "AVAILABLE"
            if valid and observation and observation.ordinary_usage_allowed is True
            else "EXHAUSTED"
            if valid and observation and observation.ordinary_usage_allowed is False
            else "UNKNOWN"
        )
        if valid and observation:
            observation = replace(observation, source_invocation_id=acquisition_id)
        if state != "UNKNOWN" or health.status != ProviderHealthStatus.EXHAUSTED:
            health.status = (
                ProviderHealthStatus.AVAILABLE
                if state == "AVAILABLE"
                else ProviderHealthStatus.EXHAUSTED
                if state == "EXHAUSTED"
                else ProviderHealthStatus.UNKNOWN
            )
            health.last_result_class = (
                ProviderResultClass.SUCCESS
                if state == "AVAILABLE"
                else ProviderResultClass.QUOTA_LIMIT
                if state == "EXHAUSTED"
                else ProviderResultClass.UNKNOWN_ERROR
            )
            health.last_error_summary = (
                None
                if state == "AVAILABLE"
                else "Capacity unavailable or not authoritatively observable."
            )
            health.last_probe_at = observation.observed_at if valid and observation else now
            health.updated_at = now
            if valid and observation:
                health.model = observation.model
            if state == "AVAILABLE":
                health.last_success_at = observation.observed_at if observation else now
                health.consecutive_failures = 0
            elif state == "EXHAUSTED":
                health.last_failure_at = observation.observed_at if observation else now
                health.consecutive_failures += 1
        else:
            # An unobservable refresh cannot erase a previously verified exhaustion.
            health.last_error_summary = "Capacity refresh is currently unobservable."
            health.updated_at = now
            health.last_probe_at = now
        if state == "EXHAUSTED":
            assert observation is not None
            self.uow.capacity_windows.save(
                CapacityWindow(
                    provider=provider,
                    model=observation.model,
                    quota_exhausted_at=observation.observed_at,
                    capacity_reset_at=observation.capacity_reset_at,
                    source_signal=observation.source_signal,
                    created_at=now,
                )
            )
        self.uow.provider_health.save(health)
        account_fingerprint = None
        if observation and observation.account_id:
            raw_acc = observation.account_id
            account_fingerprint = (
                raw_acc
                if len(raw_acc) == 64 and all(c in "0123456789abcdef" for c in raw_acc)
                else hashlib.sha256(raw_acc.encode()).hexdigest()
            )
        source_session_fingerprint = None
        if observation and observation.source_session_id:
            source_session_fingerprint = hashlib.sha256(
                observation.source_session_id.encode()
            ).hexdigest()
        payload = {
            "provider": provider,
            "model": observation.model if observation else None,
            "account_fingerprint": account_fingerprint,
            "source_session_fingerprint": source_session_fingerprint,
            "source_invocation_id": observation.source_invocation_id
            if valid and observation
            else None,
            "quota_scope": observation.quota_scope if valid and observation else None,
            "observed_at": observation.observed_at.isoformat() if observation else now.isoformat(),
            "expires_at": observation.expires_at.isoformat() if observation else now.isoformat(),
            "source": observation.source_signal.value
            if observation
            else CapacitySignalSource.UNKNOWN.value,
            "ordinary_usage_allowed": observation.ordinary_usage_allowed
            if valid and observation
            else None,
            "available_budget_usd": str(observation.available_budget_usd)
            if valid and observation and observation.available_budget_usd is not None
            else None,
            "state": state,
        }
        if valid and observation and observation.source_invocation_id:
            self._issued_capacity_evidence[observation.source_invocation_id] = hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
        self.uow.events.save(
            Event(
                event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                project_id=project_id,
                payload=payload,
                timestamp=observation.observed_at if valid and observation else now,
            )
        )
        pricing_repo = getattr(self.uow, "pricing_snapshots", None)
        if (
            state == "AVAILABLE"
            and valid
            and observation is not None
            and account_fingerprint
            and observation.model
            and observation.prompt_price_per_token is not None
            and observation.output_price_per_token is not None
            and pricing_repo is not None
        ):
            request_price = (
                observation.additional_cost_per_request
                if observation.additional_cost_per_request is not None
                else Decimal("0")
            )
            pricing_source = observation.pricing_source or "openrouter_catalog_api"
            existing = pricing_repo.list_by_model(observation.model)
            has_recent_same_price = any(
                item.is_verified
                and item.provider == provider
                and item.account_fingerprint == account_fingerprint
                and item.billing_origin == provider
                and item.canonical_model_identity == observation.model
                and item.currency == "USD"
                and item.source == pricing_source
                and item.prompt_price_per_token == observation.prompt_price_per_token
                and item.output_price_per_token == observation.output_price_per_token
                and item.additional_cost_per_request == request_price
                and item.observed_at.tzinfo is not None
                and (now - item.observed_at).total_seconds() <= 86400
                for item in existing
            )
            if not has_recent_same_price:
                pricing_repo.save(
                    OpenRouterPricingSnapshot(
                        snapshot_id=str(uuid4()),
                        canonical_model_identity=observation.model,
                        routed_model_identity=observation.model,
                        prompt_price_per_token=observation.prompt_price_per_token,
                        output_price_per_token=observation.output_price_per_token,
                        additional_cost_per_request=request_price,
                        currency="USD",
                        source=pricing_source,
                        provider=provider,
                        account_fingerprint=account_fingerprint,
                        billing_origin=provider,
                        observed_at=observation.observed_at,
                    )
                )
        self.uow.commit()
        return state == "AVAILABLE"

    async def refresh_capacity_from_read_only_source(
        self, provider: str, model: str | None = None, project_id: str | None = None
    ) -> bool:
        """Refresh capacity only from an adapter's explicit non-inference source."""
        self._validate_primary(provider)
        adapter = get_provider_adapter(provider)
        reader = getattr(adapter, "read_capacity_observation", None)
        if not getattr(adapter, "supports_read_only_capacity_observation", False) or not callable(
            reader
        ):
            return False
        if not await adapter.check_cli_present() or not await adapter.check_auth_ready():
            return self.record_capacity_observation(provider, None)
        try:
            reader_sig = inspect.signature(reader)
            if "selected_model" in reader_sig.parameters:
                observation = await reader(timeout_seconds=15.0, selected_model=model)
            else:
                observation = await reader(timeout_seconds=15.0)
        except Exception:
            logger.info("Read-only capacity source unavailable for %s", provider)
            observation = None
        return self._persist_capacity_observation(
            provider,
            observation,
            acquisition_id=str(uuid4()) if observation is not None else None,
            selected_model=model,
            project_id=project_id,
        )

    def list_existing_health(self) -> list[ProviderHealth]:
        """Purely list observed providers, retaining defaults for legacy primary adapters."""
        observed = {item.provider: item for item in self.uow.provider_health.list_all()}
        for provider in PRIMARY_PROVIDERS:
            observed.setdefault(
                provider,
                ProviderHealth(
                    health_id=f"ph-{provider}",
                    provider=provider,
                    status=ProviderHealthStatus.UNKNOWN,
                    consecutive_failures=0,
                    updated_at=utc_now(),
                ),
            )
        return [observed[provider] for provider in sorted(observed)]

    def list_all_health(self) -> list[ProviderHealth]:
        """List health for all tracked providers without side effects."""
        return self.list_existing_health()

    def list_all_health_with_capacity(self) -> list[tuple[ProviderHealth, CapacityWindow | None]]:
        """Return health with its authoritative latest capacity window."""
        return [
            (health, self.uow.capacity_windows.get_latest_for_provider(health.provider))
            for health in self.list_existing_health()
        ]

    def set_operator_expected_reset(self, provider: str, reset_at: datetime) -> CapacityWindow:
        """Record an operator-reported expected provider recovery time."""
        self._validate_primary(provider)
        now = utc_now()
        if reset_at.tzinfo is None:
            reset_at = reset_at.replace(tzinfo=UTC)

        window = CapacityWindow(
            provider=provider,
            quota_exhausted_at=now,
            capacity_reset_at=reset_at,
            source_signal=CapacitySignalSource.OPERATOR_REPORTED,
            created_at=now,
        )
        self.uow.capacity_windows.save(window)
        self.uow.events.save(
            Event(
                event_type=EventType.PROVIDER_HEALTH_UPDATED,
                payload={
                    "provider": provider,
                    "reset_source": "OPERATOR_REPORTED",
                    "capacity_reset_at": reset_at.isoformat(),
                },
                timestamp=now,
            )
        )
        self.uow.commit()
        return window

    def record_outcome(
        self,
        outcome: NormalizedProviderResult,
        observed_at: datetime | None = None,
    ) -> ProviderHealth:
        """Record an operation outcome and update health/capacity states accordingly."""
        self._validate_primary(outcome.provider)
        role = outcome.role.strip().lower()
        is_primary_stage = role in {
            "thinking", "thinker", "execution", "implementer", "reviewer", "independent_review"
        } and outcome.provider not in READ_ONLY_REVIEW_PROVIDERS
        if role in {"fallback", "backup", "secondary"} or (
            not is_primary_stage and outcome.provider not in READ_ONLY_REVIEW_PROVIDERS
        ):
            # Fallback and auxiliary roles must not manufacture primary capacity evidence.
            return self.get_health(outcome.provider)
        current = self.get_health(outcome.provider)
        now = observed_at or utc_now()
        prev_status = current.status

        if outcome.result_class == ProviderResultClass.SUCCESS:
            # Clean success resets consecutive failures and restores AVAILABLE status
            new_health = self.uow.provider_health.update_health(
                provider=outcome.provider,
                status=ProviderHealthStatus.AVAILABLE.value,
                result_class=outcome.result_class.value,
                error_summary=outcome.summary,
                consecutive_failures=0,
                observation_timestamp=now,
            )
            if prev_status != ProviderHealthStatus.AVAILABLE and is_primary_stage:
                self.uow.events.save(
                    Event(
                        event_type=(
                            EventType.PRIMARY_CAPACITY_RECOVERED
                            if outcome.provider in PRIMARY_PROVIDERS
                            else EventType.PROVIDER_HEALTH_UPDATED
                        ),
                        payload={
                            "provider": outcome.provider,
                            "role": outcome.role,
                            "previous_status": prev_status.value,
                            "new_status": ProviderHealthStatus.AVAILABLE.value,
                        },
                        timestamp=now,
                    )
                )
            if is_primary_stage:
                self.uow.events.save(
                    Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    payload={
                        "provider": outcome.provider,
                        "model": outcome.model,
                        "account_fingerprint": None,
                        "observed_at": now.isoformat(),
                        "expires_at": (now + CAPACITY_OBSERVATION_TTL).isoformat(),
                        "source": CapacitySignalSource.PROVIDER_EXECUTION.value,
                        "ordinary_usage_allowed": True,
                        "state": "AVAILABLE",
                    },
                    timestamp=now,
                    )
                )
            self.uow.commit()
            return new_health

        elif outcome.result_class in {
            ProviderResultClass.QUOTA_LIMIT,
            ProviderResultClass.RATE_LIMIT,
        }:
            # Quota or rate limit exhaustion
            target_status = (
                ProviderHealthStatus.EXHAUSTED
                if outcome.result_class == ProviderResultClass.QUOTA_LIMIT
                else ProviderHealthStatus.TEMPORARILY_UNAVAILABLE
            )
            new_health = self.uow.provider_health.update_health(
                provider=outcome.provider,
                status=target_status.value,
                result_class=outcome.result_class.value,
                error_summary=outcome.summary,
                consecutive_failures=current.consecutive_failures + 1,
                observation_timestamp=now,
            )

            # Record capacity window
            retry_secs = None
            if outcome.retry_after:
                try:
                    retry_secs = int(outcome.retry_after)
                except ValueError:
                    pass

            signal_source = CapacitySignalSource.UNKNOWN
            if outcome.retry_after:
                signal_source = CapacitySignalSource.HEADER_RETRY_AFTER
            elif outcome.capacity_reset_at:
                signal_source = CapacitySignalSource.RESPONSE_BODY_TIMESTAMP

            if is_primary_stage:
                window = CapacityWindow(
                    provider=outcome.provider,
                    model=outcome.model,
                    quota_exhausted_at=now,
                    capacity_reset_at=outcome.capacity_reset_at,
                    retry_after_seconds=retry_secs,
                    source_signal=signal_source,
                    created_at=now,
                )
                self.uow.capacity_windows.save(window)

                self.uow.events.save(
                    Event(
                        event_type=EventType.PRIMARY_CAPACITY_EXHAUSTED,
                        payload={
                            "provider": outcome.provider,
                            "role": outcome.role,
                            "result_class": outcome.result_class.value,
                            "capacity_reset_at": outcome.capacity_reset_at.isoformat()
                            if outcome.capacity_reset_at
                            else None,
                            "retry_after_seconds": retry_secs,
                            "summary": outcome.summary,
                        },
                        timestamp=now,
                    )
                )
            self.uow.commit()
            return new_health

        elif outcome.result_class == ProviderResultClass.AUTH_ERROR:
            new_health = self.uow.provider_health.update_health(
                provider=outcome.provider,
                status=ProviderHealthStatus.AUTH_REQUIRED.value,
                result_class=outcome.result_class.value,
                error_summary=outcome.summary,
                consecutive_failures=current.consecutive_failures + 1,
                observation_timestamp=now,
            )
            self.uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_HEALTH_UPDATED,
                    payload={
                        "provider": outcome.provider,
                        "status": ProviderHealthStatus.AUTH_REQUIRED.value,
                        "result_class": outcome.result_class.value,
                        "summary": outcome.summary,
                    },
                    timestamp=now,
                )
            )
            self.uow.commit()
            return new_health

        else:
            # Transient error, timeout, malformed, or unknown error
            new_failures = current.consecutive_failures + 1
            target_status = current.status
            if new_failures >= self.failure_threshold:
                target_status = ProviderHealthStatus.TEMPORARILY_UNAVAILABLE

            new_health = self.uow.provider_health.update_health(
                provider=outcome.provider,
                status=target_status.value,
                result_class=outcome.result_class.value,
                error_summary=outcome.summary,
                consecutive_failures=new_failures,
                observation_timestamp=now,
            )
            self.uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_HEALTH_UPDATED,
                    payload={
                        "provider": outcome.provider,
                        "status": target_status.value,
                        "consecutive_failures": new_failures,
                        "result_class": outcome.result_class.value,
                        "summary": outcome.summary,
                    },
                    timestamp=now,
                )
            )
            self.uow.commit()
            return new_health

    def _probe_config(self, provider: str) -> ProbeConfig:
        if provider in self.probe_configs:
            return self.probe_configs[provider]
        return self.probe_config or ProbeConfig()

    def _get_probe_lock(self, provider: str) -> asyncio.Lock:
        lock = self._probe_locks.get(provider)
        if lock is None:
            lock = asyncio.Lock()
            self._probe_locks[provider] = lock
        return lock

    def _probe_eligible(
        self,
        provider: str,
        health: ProviderHealth,
        baseline_at: datetime | None = None,
    ) -> bool:
        cfg = self._probe_config(provider)
        failures = max(0, health.consecutive_probe_failures)
        backoff = 0
        if failures >= 1:
            backoff = min(
                cfg.backoff_base_seconds * (2 ** (failures - 1)),
                cfg.backoff_max_seconds,
            )
        interval = max(cfg.cooldown_seconds, backoff)

        anchor = health.last_probe_at
        if anchor is None:
            # No prior probe: anchor first-probe eligibility to the exhaustion
            # baseline (the authoritative capacity window) so the first expensive
            # recovery probe still respects the configured cooldown rather than
            # firing immediately on unknown reset.
            anchor = baseline_at
            if anchor is None:
                return True
        if anchor.tzinfo is None:
            anchor = anchor.replace(tzinfo=UTC)
        eligible_at = anchor + timedelta(seconds=interval)
        return utc_now() >= eligible_at

    def _record_probe_attempt(self, provider: str, succeeded: bool) -> None:
        health = self.get_health(provider)
        if succeeded:
            health.consecutive_probe_failures = 0
        else:
            health.consecutive_probe_failures = health.consecutive_probe_failures + 1
        health.last_probe_at = utc_now()
        self.uow.provider_health.save(health)
        self.uow.commit()

    def _try_reserve_expensive_probe(
        self,
        provider: str,
        cfg: ProbeConfig,
        baseline_at: datetime | None = None,
    ) -> bool:
        """Atomically evaluate and reserve an expensive-probe dispatch slot.

        Locks the provider's health row ``FOR UPDATE`` so competing PostgreSQL
        sessions serialize on the same physical row, then re-evaluates
        cooldown/backoff eligibility, the rolling one-hour window, and the
        per-window maximum against the freshly locked state. The reservation is
        committed in the same transaction as the lock, so the lock is released
        only after the reservation is durable and before the external probe is
        dispatched. Returns True only when this caller durably reserved the slot.
        """
        fresh = self.uow.provider_health.get_by_provider_for_update(provider)
        if fresh is None:
            # get_health above materialized the row; a missing row means we cannot
            # reserve. Release the (vacuous) lock and decline.
            self.uow.rollback()
            return False

        if not self._probe_eligible(provider, fresh, baseline_at=baseline_at):
            self.uow.rollback()
            return False

        now = utc_now()
        started = fresh.probe_window_started_at
        if started is not None and started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        if started is None or (now - started) >= timedelta(seconds=3600):
            # Roll the fixed one-hour window in place; no intermediate commit so
            # the FOR UPDATE lock is held across the entire evaluation+reservation.
            fresh.probe_window_started_at = now
            fresh.probe_count_in_window = 0

        if fresh.probe_count_in_window >= cfg.max_per_hour:
            # Bound suppression evidence: at most one suppression event per
            # provider per hour, regardless of scheduler tick count.
            if not self._suppression_already_recorded(provider):
                self.uow.events.save(
                    Event(
                        event_type=EventType.PROVIDER_PROBE_SUPPRESSED,
                        payload={
                            "provider": provider,
                            "kind": "expensive",
                            "reason": "MAX_PER_HOUR",
                        },
                        timestamp=now,
                    )
                )
                self.uow.commit()
            else:
                self.uow.rollback()
            return False

        # Reserve the dispatch slot AND mark the dispatch time durably so queued
        # callers (in-process and cross-session) observe an updated last_probe_at
        # and probe_count_in_window and fail the cooldown/backoff or max-per-hour
        # check rather than dispatching additional expensive probes.
        fresh.probe_count_in_window += 1
        fresh.last_probe_at = now
        self.uow.provider_health.save(fresh)
        self.uow.commit()
        return True

    def _suppression_already_recorded(self, provider: str) -> bool:
        cutoff = utc_now() - timedelta(seconds=3600)
        return (
            self.uow.events.count_events(
                event_type=EventType.PROVIDER_PROBE_SUPPRESSED.value,
                provider=provider,
                since=cutoff,
            )
            > 0
        )

    def _has_actionable_ready_work_for_provider(self, provider: str) -> bool:
        """F1 has no local admission queue, so probes cannot be work-triggered."""
        return False

    async def check_and_probe_provider(
        self,
        provider: str,
        probe_fn: Callable[[], Coroutine[Any, Any, bool]] | None = None,
    ) -> bool:
        """Check provider availability; if reset timestamp has elapsed, execute probe before restoring available."""
        self._validate_primary(provider)
        health = self.get_health(provider)

        if health.status == ProviderHealthStatus.AVAILABLE and self.has_fresh_capacity_evidence(
            provider
        ):
            return True

        if health.status == ProviderHealthStatus.AUTH_REQUIRED:
            logger.info(
                f"Provider '{provider}' health status is AUTH_REQUIRED; "
                "bypassing automatic probes until explicit re-authentication."
            )
            return False

        # Known future reset: never probe before the reset window.
        latest_window = self.uow.capacity_windows.get_latest_for_provider(provider)
        if latest_window and latest_window.capacity_reset_at:
            reset_at = latest_window.capacity_reset_at
            if reset_at.tzinfo is None:
                reset_at = reset_at.replace(tzinfo=UTC)
            if reset_at > utc_now():
                return False

        managed_probe = probe_fn is None
        expensive = False
        verifies_capacity = True  # injected probe_fn: caller's probe is authoritative
        adapter = None

        if managed_probe:
            adapter = get_provider_adapter(provider)

            # Readiness gate: never dispatch an inference-capable capacity probe when
            # local CLI presence or authentication readiness is known to have failed.
            if not await adapter.check_cli_present():
                self.uow.provider_health.update_health(
                    provider=provider,
                    status=ProviderHealthStatus.MISCONFIGURED.value,
                    result_class=ProviderResultClass.UNKNOWN_ERROR.value,
                    error_summary=(
                        "Provider CLI executable is not present; readiness failed without inference"
                    ),
                )
                self.uow.events.save(
                    Event(
                        event_type=EventType.PROVIDER_HEALTH_UPDATED,
                        payload={
                            "provider": provider,
                            "status": ProviderHealthStatus.MISCONFIGURED.value,
                            "reason": "CLI_NOT_PRESENT",
                        },
                        timestamp=utc_now(),
                    )
                )
                self.uow.commit()
                return False

            if not await adapter.check_auth_ready():
                self.uow.provider_health.update_health(
                    provider=provider,
                    status=ProviderHealthStatus.AUTH_REQUIRED.value,
                    result_class=ProviderResultClass.AUTH_ERROR.value,
                    error_summary=(
                        "Provider authentication is unavailable; readiness failed without inference"
                    ),
                )
                self.uow.events.save(
                    Event(
                        event_type=EventType.PROVIDER_HEALTH_UPDATED,
                        payload={
                            "provider": provider,
                            "status": ProviderHealthStatus.AUTH_REQUIRED.value,
                            "reason": "AUTH_NOT_READY",
                        },
                        timestamp=utc_now(),
                    )
                )
                self.uow.commit()
                return False

            if adapter.supports_read_only_capacity_observation:
                return await self.refresh_capacity_from_read_only_source(provider)

            expensive = bool(adapter.probe_is_expensive)
            verifies_capacity = bool(adapter.probe_verifies_capacity)

            if expensive:
                # Gated expensive probe check: do NOT run expensive probes continuously when no READY work exists
                if not self._has_actionable_ready_work_for_provider(provider):
                    logger.debug(
                        f"Skipping expensive probe for {provider}: no actionable READY work waiting."
                    )
                    return False

                cfg = self._probe_config(provider)
                async with self._get_probe_lock(provider):
                    # The in-process lock serializes callers within this instance.
                    # The FOR UPDATE row lock inside _try_reserve_expensive_probe is
                    # the canonical cross-session boundary: it also serializes other
                    # SchedulerService / ProviderHealthService instances sharing
                    # PostgreSQL, so a stale shared read can never reserve twice.
                    if not self._try_reserve_expensive_probe(
                        provider,
                        cfg,
                        baseline_at=(latest_window.quota_exhausted_at if latest_window else None),
                    ):
                        return False
            else:
                if not self._probe_eligible(
                    provider,
                    health,
                    baseline_at=(latest_window.quota_exhausted_at if latest_window else None),
                ):
                    return False

            async def _default_probe() -> bool:
                return await adapter.probe_availability(timeout_seconds=30.0)

            probe_fn = _default_probe

        logger.info(
            f"Provider {provider} reset window elapsed or probe eligible. Executing availability probe."
        )
        try:
            probe_success = await asyncio.wait_for(probe_fn(), timeout=30.0)
        except Exception as e:
            logger.warning(f"Availability probe for {provider} raised exception or timed out: {e}")
            probe_success = False

        if managed_probe:
            self._record_probe_attempt(provider, succeeded=probe_success)
            if expensive:
                self.uow.events.save(
                    Event(
                        event_type=EventType.PROVIDER_PROBE_EXECUTED,
                        payload={
                            "provider": provider,
                            "kind": "expensive",
                            "result": "success" if probe_success else "failure",
                            "expensive": True,
                        },
                        timestamp=utc_now(),
                    )
                )
                self.uow.commit()

        if probe_success and verifies_capacity:
            logger.info(f"Availability probe for {provider} SUCCEEDED. Transitioning to AVAILABLE.")
            self.uow.provider_health.update_health(
                provider=provider,
                status=ProviderHealthStatus.AVAILABLE.value,
                result_class=ProviderResultClass.SUCCESS.value,
                error_summary="Recovered via successful capacity reset probe",
                consecutive_failures=0,
            )
            self.uow.events.save(
                Event(
                    event_type=EventType.PRIMARY_CAPACITY_RECOVERED,
                    payload={
                        "provider": provider,
                        "probe_verified": True,
                        "status": ProviderHealthStatus.AVAILABLE.value,
                    },
                    timestamp=utc_now(),
                )
            )
            self.uow.commit()
            return True
        elif probe_success:
            # Readiness/reachability probe succeeded but does NOT verify inference
            # capacity recovery (e.g. Antigravity `agy models`). Preserve UNKNOWN
            # capacity: never promote an exhausted provider on a non-inference signal.
            logger.info(
                f"Readiness probe for {provider} succeeded but does not verify capacity; "
                "provider remains in its current non-available state."
            )
            self.uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_HEALTH_UPDATED,
                    payload={
                        "provider": provider,
                        "status": health.status.value,
                        "reason": "READINESS_CONFIRMED_CAPACITY_UNKNOWN",
                    },
                    timestamp=utc_now(),
                )
            )
            self.uow.commit()
            return False
        else:
            logger.warning(
                f"Availability probe for {provider} FAILED. Provider remains unavailable."
            )
            signal = None
            if managed_probe and adapter:
                last_output = getattr(adapter, "_last_probe_output", "")
                last_code = getattr(adapter, "_last_exit_code", 1)
                signal = adapter.extract_capacity_signal(last_output, exit_code=last_code)

            if signal and signal.result_class == ProviderResultClass.AUTH_ERROR:
                self.uow.provider_health.update_health(
                    provider=provider,
                    status=ProviderHealthStatus.AUTH_REQUIRED.value,
                    result_class=ProviderResultClass.AUTH_ERROR.value,
                    error_summary=signal.summary,
                )
                self.uow.events.save(
                    Event(
                        event_type=EventType.PROVIDER_HEALTH_UPDATED,
                        payload={
                            "provider": provider,
                            "status": ProviderHealthStatus.AUTH_REQUIRED.value,
                            "result_class": ProviderResultClass.AUTH_ERROR.value,
                            "summary": signal.summary,
                        },
                        timestamp=utc_now(),
                    )
                )
                self.uow.commit()
                return False

            self.uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_PROBE_FAILED,
                    payload={
                        "provider": provider,
                        "probe_verified": False,
                        "status": health.status.value,
                    },
                    timestamp=utc_now(),
                )
            )
            self.uow.commit()
            return False

    async def probe_unavailable_providers(self) -> list[str]:
        """Proactively probe all currently unavailable providers in background without creating Runs/Jobs.

        Enumerates only existing health records: a provider with no persisted row is
        not synthesized into AVAILABLE by observation/probe preparation. Health truth
        is updated only from actual probe evidence.
        """
        all_health = self.uow.provider_health.list_all()
        recovered: list[str] = []
        for h in all_health:
            if h.status != ProviderHealthStatus.AVAILABLE or not self.has_fresh_capacity_evidence(
                h.provider
            ):
                success = await self.check_and_probe_provider(h.provider)
                if success:
                    recovered.append(h.provider)
        return recovered

    def is_pair_available(self, implementer: str, reviewer: str) -> tuple[bool, str | None]:
        """Verify that both primary roles in the complementary pair are currently AVAILABLE."""
        self._validate_primary(implementer)
        self._validate_primary(reviewer)

        imp_health = self.get_existing_health(implementer)
        rev_health = self.get_existing_health(reviewer)

        imp_status = imp_health.status if imp_health else ProviderHealthStatus.UNKNOWN
        rev_status = rev_health.status if rev_health else ProviderHealthStatus.UNKNOWN

        if imp_status != ProviderHealthStatus.AVAILABLE:
            return False, f"Primary implementer '{implementer}' is {imp_status.value}"
        if rev_status != ProviderHealthStatus.AVAILABLE:
            return False, f"Primary reviewer '{reviewer}' is {rev_status.value}"

        return True, None
