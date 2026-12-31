"""Pre-send cumulative budget gate for individual OpenCode provider requests."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Awaitable, Callable

from sqlalchemy.orm import sessionmaker


@dataclass(frozen=True)
class OpenCodeStageBudget:
    reservation_id: str
    canonical_model: str
    max_requests: int | None
    max_input_tokens: int | None
    max_output_tokens: int | None
    max_cost_usd: Decimal | None
    prompt_price_per_token: Decimal
    output_price_per_token: Decimal
    wire_model: str | None = None
    upstream_model: str | None = None
    additional_cost_per_request: Decimal = Decimal("0")
    timeout_seconds: float = 120


@dataclass(frozen=True)
class BudgetGateDecision:
    allowed: bool
    reason: str
    request_number: int | None = None
    reserved_input_tokens: int = 0
    reserved_output_tokens: int = 0
    reserved_cost_usd: Decimal = Decimal("0")


class OpenCodeBudgetGate:
    """Atomically reserve a conservative upper bound before provider forwarding.

    Input-token estimation uses the byte length of the complete JSON body. Since
    every token must encode at least one input byte, this overestimates supported
    UTF-8 request payloads and fails closed for unsupported request shapes.
    Reservations are not released on timeout or transport failure because the
    provider may have received and billed the request.
    """

    def __init__(
        self,
        budget: OpenCodeStageBudget,
        *,
        durable_reserver: Callable[..., tuple[bool, str, int | None, int, int, Decimal] | None]
        | None = None,
    ) -> None:
        self.budget = budget
        self.durable_reserver = durable_reserver
        self._lock = asyncio.Lock()
        self._requests = 0
        self._input_tokens = 0
        self._output_tokens = 0
        self._cost = Decimal("0")
        self.request_log: list[object] = []

    async def reserve_before_send(self, body: bytes) -> tuple[BudgetGateDecision, dict | None]:
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return BudgetGateDecision(False, "REQUEST_BODY_INVALID"), None
        expected_model = self.budget.wire_model or self.budget.canonical_model
        if not isinstance(payload, dict) or payload.get("model") != expected_model:
            return BudgetGateDecision(False, "MODEL_IDENTITY_MISMATCH"), None
        if self._contains_multimodal(payload):
            return BudgetGateDecision(False, "UNSUPPORTED_MULTIMODAL_REQUEST"), None
        output_tokens = payload.get("max_completion_tokens", payload.get("max_tokens"))
        if type(output_tokens) is not int or output_tokens <= 0:
            return BudgetGateDecision(False, "OUTPUT_TOKEN_BOUND_MISSING"), None
        if (
            self.budget.max_output_tokens is not None
            and output_tokens > self.budget.max_output_tokens
        ):
            return BudgetGateDecision(False, "OUTPUT_TOKEN_BOUND_EXCEEDED"), None
        input_tokens = len(body)
        request_cost = (
            Decimal(input_tokens) * self.budget.prompt_price_per_token
            + Decimal(output_tokens) * self.budget.output_price_per_token
            + self.budget.additional_cost_per_request
        )
        if not request_cost.is_finite() or request_cost < 0:
            return BudgetGateDecision(False, "VERIFIED_PRICE_INVALID"), None

        async with self._lock:
            if self.durable_reserver is not None:
                try:
                    durable = await asyncio.to_thread(
                        self.durable_reserver,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        amount_usd=request_cost,
                    )
                except Exception:
                    durable = None
                if durable is None:
                    return BudgetGateDecision(False, "DURABLE_STAGE_BUDGET_UNAVAILABLE"), None
                allowed, reason, request_number, used_input, used_output, used_cost = durable
                if not allowed:
                    return BudgetGateDecision(
                        False, reason, None, used_input, used_output, used_cost
                    ), None
                self._requests = max(self._requests, request_number or 0)
                self._input_tokens = used_input
                self._output_tokens = used_output
                self._cost = used_cost
                return (
                    BudgetGateDecision(
                        True, reason, request_number, used_input, used_output, used_cost
                    ),
                    payload,
                )
            request_number = self._requests + 1
            if self.budget.max_requests is not None and request_number > self.budget.max_requests:
                return BudgetGateDecision(False, "REQUEST_COUNT_LIMIT_EXCEEDED"), None
            if (
                self.budget.max_input_tokens is not None
                and self._input_tokens + input_tokens > self.budget.max_input_tokens
            ):
                return BudgetGateDecision(False, "INPUT_TOKEN_LIMIT_EXCEEDED"), None
            if (
                self.budget.max_output_tokens is not None
                and self._output_tokens + output_tokens > self.budget.max_output_tokens
            ):
                return BudgetGateDecision(False, "OUTPUT_TOKEN_LIMIT_EXCEEDED"), None
            if (
                self.budget.max_cost_usd is not None
                and self._cost + request_cost > self.budget.max_cost_usd
            ):
                return BudgetGateDecision(False, "USD_LIMIT_EXCEEDED"), None
            # Commit the conservative reservation while holding one lock and
            # before the caller can invoke the transport.
            self._requests = request_number
            self._input_tokens += input_tokens
            self._output_tokens += output_tokens
            self._cost += request_cost
            return (
                BudgetGateDecision(
                    True,
                    "RESERVED_BEFORE_SEND",
                    request_number,
                    self._input_tokens,
                    self._output_tokens,
                    self._cost,
                ),
                payload,
            )

    async def forward(
        self,
        body: bytes,
        sender: Callable[[dict], Awaitable[bytes]],
    ) -> tuple[BudgetGateDecision, bytes | None]:
        decision, payload = await self.reserve_before_send(body)
        if not decision.allowed or payload is None:
            return decision, None
        try:
            async with asyncio.timeout(self.budget.timeout_seconds):
                response = await sender(payload)
        except TimeoutError:
            return BudgetGateDecision(
                False,
                "PROVIDER_REQUEST_TIMEOUT",
                decision.request_number,
                decision.reserved_input_tokens,
                decision.reserved_output_tokens,
                decision.reserved_cost_usd,
            ), None
        return decision, response

    @staticmethod
    def _contains_multimodal(value: object) -> bool:
        if isinstance(value, dict):
            if any(key in value for key in ("image_url", "input_audio", "audio_url", "video_url")):
                return True
            return any(OpenCodeBudgetGate._contains_multimodal(child) for child in value.values())
        if isinstance(value, list):
            return any(OpenCodeBudgetGate._contains_multimodal(child) for child in value)
        return False


def parse_decimal(value: Decimal | str | int | float) -> Decimal | None:
    """Normalize persisted verified price fields without accepting NaN/Infinity."""
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return result if result.is_finite() and result >= 0 else None


@dataclass(frozen=True)
class AuthorizedStageBudgetContext:
    budget: OpenCodeStageBudget
    eligibility: object
    provider_base_url: str
    durable_reserver: Callable[..., tuple[bool, str, int | None, int, int, Decimal] | None]


def prepare_authorized_opencode_stage_budget(
    *,
    uow: object,
    run: object,
    capability: object,
    role: str,
    billing_account_key: str | None,
    provider_base_url: str,
    stage: str,
    recovery_authorization_id: str | None = None,
) -> tuple[AuthorizedStageBudgetContext | None, str | None]:
    """Open or reuse one durable, exact-identity budget for a normal Run stage.

    Explicit operator ceilings apply when configured. Without an operator cost
    ceiling, fresh provider-reported spendable budget supplies the monetary cap.
    Capacity must come from a fresh, adapter-issued model/account observation. The budget row is committed before
    any model request and its per-request callback uses independent PostgreSQL
    sessions so gateway/process reconstruction retains the same counters.
    """
    from minime.adapters.provider_adapter import get_provider_adapter
    from minime.domain.models import BudgetReservation
    from minime.services.stage_eligibility import (
        StageExecutionIdentity,
        evaluate_stage_eligibility,
    )

    provider = str(getattr(capability, "provider", "") or "").strip().lower()
    canonical_model = str(getattr(capability, "model", "") or "").strip()
    api_key_env = str(getattr(capability, "api_key_env", "") or "").strip()
    configured_max_cost = parse_decimal(getattr(capability, "stage_max_cost_usd", None))
    max_requests = getattr(capability, "stage_max_requests", None)
    max_input = getattr(capability, "stage_max_input_tokens", None)
    max_output = getattr(capability, "stage_max_output_tokens", None)
    if not provider or not canonical_model:
        return None, "OPENCODE_PRIMARY_PROVIDER_CONFIGURATION_UNAVAILABLE"
    if any(
        value is not None and (type(value) is not int or value <= 0)
        for value in (max_requests, max_input, max_output)
    ):
        return None, "OPENCODE_STAGE_BUDGET_LIMITS_INVALID"
    if not billing_account_key:
        return None, "OPENCODE_BILLING_CREDENTIAL_MISSING"

    try:
        provider_adapter = get_provider_adapter(provider)
    except ValueError:
        return None, "OPENCODE_PRIMARY_PROVIDER_ADAPTER_UNAVAILABLE"
    valid_capacity_sources = {
        signal.value
        for signal in getattr(
            provider_adapter,
            "valid_capacity_source_signals",
            {getattr(provider_adapter, "capacity_source_signal", None)},
        )
        if signal is not None
    }
    if not getattr(provider_adapter, "supports_read_only_capacity_observation", False):
        return None, "OPENCODE_PRIMARY_PROVIDER_CAPACITY_SOURCE_UNAVAILABLE"
    api_key_env = api_key_env or str(getattr(provider_adapter, "api_key_env", "") or "").strip()
    if not api_key_env:
        return None, "OPENCODE_PRIMARY_PROVIDER_CONFIGURATION_UNAVAILABLE"

    account_fingerprint = hashlib.sha256(billing_account_key.encode()).hexdigest()
    now = datetime.now(UTC)
    events = getattr(uow, "events").list_events(project_id=run.project_id, limit=1000)
    capacity = next(
        (
            event
            for event in events
            if event.event_type.value == "PROVIDER_CAPACITY_OBSERVED"
            and event.payload.get("provider") == provider
            and isinstance(event.payload.get("model"), str)
            and event.payload["model"].strip().lower() == canonical_model.lower()
            and event.payload.get("account_fingerprint") == account_fingerprint
            and event.payload.get("source") in valid_capacity_sources
            and event.payload.get("source_invocation_id")
            and _fresh_capacity_event(event.payload, now)
            and (
                configured_max_cost is None
                or (
                    event.payload.get("state") == "AVAILABLE"
                    and event.payload.get("ordinary_usage_allowed") is True
                    and event.payload.get("quota_scope")
                )
            )
        ),
        None,
    )
    if capacity is None:
        return None, "OPENCODE_MODEL_CAPACITY_EVIDENCE_MISSING_OR_STALE"
    available_budget = parse_decimal(capacity.payload.get("available_budget_usd"))
    if configured_max_cost is not None:
        if available_budget is None:
            return None, "OPENCODE_PROVIDER_REPORTED_BUDGET_UNAVAILABLE"
        if available_budget <= 0:
            return None, "OPENCODE_PROVIDER_REPORTED_BUDGET_UNAVAILABLE"
        max_cost: Decimal | None = configured_max_cost
        if max_cost <= 0:
            return None, "OPENCODE_STAGE_BUDGET_LIMITS_INVALID"
        if available_budget < max_cost:
            return None, "OPENCODE_PROVIDER_REPORTED_BUDGET_BELOW_STAGE_LIMIT"
    else:
        max_cost = None
    persisted_reserved_amount = max_cost if max_cost is not None else Decimal("0")

    snapshots = getattr(uow, "pricing_snapshots").list_by_model(capacity.payload["model"])
    snapshot = next(
        (
            item
            for item in snapshots
            if (
                item.is_verified
                and item.provider == provider
                and item.account_fingerprint == account_fingerprint
                and item.billing_origin in ({provider, "deepseek_direct"} if provider == "deepseek" else {provider})
                and item.canonical_model_identity == canonical_model
                and item.currency == "USD"
                and item.observed_at.tzinfo is not None
                and item.observed_at <= now
                and (now - item.observed_at).total_seconds() <= 30 * 86400
            )
        ),
        None,
    )
    if snapshot is None:
        return None, "OPENCODE_VERIFIED_MODEL_PRICE_MISSING_OR_MISMATCHED"

    bind = getattr(getattr(uow, "session", None), "get_bind", lambda: None)()
    if bind is None:
        return None, "OPENCODE_DURABLE_BUDGET_DATABASE_UNAVAILABLE"

    job_id = getattr(run, "active_job_id", None)
    if not job_id:
        return None, "OPENCODE_STAGE_RUN_JOB_BINDING_MISSING"
    normalized_stage = stage.strip().upper()
    if not normalized_stage:
        return None, "OPENCODE_STAGE_IDENTITY_MISSING"
    recovery_suffix = f":recovery:{recovery_authorization_id}" if recovery_authorization_id else ""
    authorization_id = hashlib.sha256(
        f"{run.project_id}:{run.run_id}:{normalized_stage}:{role}:{provider}:{account_fingerprint}:"
        f"{canonical_model}:{max_cost}:{max_requests}:{max_input}:{max_output}{recovery_suffix}".encode()
    ).hexdigest()
    accepted_amounts = {
        persisted_reserved_amount,
        persisted_reserved_amount.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP),
    }
    idempotency_key = f"opencode-stage:{run.run_id}:{normalized_stage}:{role}{recovery_suffix}"
    reservation_repo = getattr(uow, "budget_reservations")
    reservation = reservation_repo.get_by_idempotency_key(idempotency_key)
    if reservation is None:
        reservation = BudgetReservation(
            project_id=run.project_id,
            job_id=job_id,
            run_id=run.run_id,
            change_id=run.change_name,
            role=role,
            canonical_model_identity=canonical_model,
            reserved_amount_usd=persisted_reserved_amount,
            status="RESERVED",
            pricing_snapshot_id=snapshot.snapshot_id,
            correlation_id=idempotency_key,
            provider=provider,
            account_fingerprint=account_fingerprint,
            stage=normalized_stage,
            billing_origin=provider,
            authorization_id=authorization_id,
            idempotency_key=idempotency_key,
            max_requests=max_requests,
            max_input_tokens=max_input,
            max_output_tokens=max_output,
        )
        reservation_repo.save(reservation)
        uow.commit()
    else:
        same_identity_and_limits = (
            reservation.status == "RESERVED"
            and reservation.project_id == run.project_id
            and reservation.job_id == job_id
            and reservation.run_id == run.run_id
            and reservation.change_id == run.change_name
            and reservation.role == role
            and reservation.provider == provider
            and reservation.account_fingerprint == account_fingerprint
            and reservation.canonical_model_identity == canonical_model
            and reservation.pricing_snapshot_id == snapshot.snapshot_id
            and reservation.stage == normalized_stage
            and reservation.max_requests == max_requests
            and reservation.max_input_tokens == max_input
            and reservation.max_output_tokens == max_output
        )
        if (
            same_identity_and_limits
            and configured_max_cost is None
            and reservation.reserved_amount_usd > 0
        ):
            # Migrate a pre-change informational reservation in-place so the
            # same Run/stage resumes with preserved counters and no duplicates.
            reservation.reserved_amount_usd = Decimal("0")
            reservation.authorization_id = authorization_id
            reservation_repo.save(reservation)
            uow.commit()
        elif not (
            same_identity_and_limits
            and reservation.authorization_id == authorization_id
            and reservation.reserved_amount_usd in accepted_amounts
        ):
            return None, "OPENCODE_STAGE_BUDGET_RESERVATION_CONFLICT"

    identity = StageExecutionIdentity(
        role=role,
        harness="opencode",
        billing_provider=provider,
        billing_account=account_fingerprint,
        canonical_model=canonical_model,
        quota_scope=str(capacity.payload.get("quota_scope") or "openrouter_informational_unbounded"),
    )
    observed_at = datetime.fromisoformat(capacity.payload["observed_at"])
    eligibility = evaluate_stage_eligibility(
        identity=identity,
        supported_stages=frozenset({normalized_stage}),
        stage=normalized_stage,
        authorized=bool(getattr(capability, "enabled", False)),
        provider_healthy=True,
        capacity_identity=identity,
        capacity_observed_at=observed_at,
        budget_authorized=True,
        budget_reservation_id=reservation.reservation_id,
        now=now,
    )
    if not eligibility.eligible:
        return None, eligibility.reason or "OPENCODE_STAGE_INELIGIBLE"

    session_factory = sessionmaker(bind=bind, expire_on_commit=False)

    def reserve_request(*, input_tokens: int, output_tokens: int, amount_usd: Decimal):
        from minime.db.repository import PostgresBudgetReservationRepository

        with session_factory() as session:
            result = PostgresBudgetReservationRepository(session).reserve_stage_request(
                reservation_id=reservation.reservation_id,
                project_id=run.project_id,
                run_id=run.run_id,
                model=canonical_model,
                provider=provider,
                account_fingerprint=account_fingerprint,
                authorization_id=reservation.authorization_id,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                amount_usd=amount_usd,
            )
            session.commit()
            return result

    upstream_model = (
        provider_adapter._catalog_model_id(canonical_model)
        if hasattr(provider_adapter, "_catalog_model_id")
        else None
    )
    return AuthorizedStageBudgetContext(
        budget=OpenCodeStageBudget(
            reservation_id=reservation.reservation_id,
            canonical_model=canonical_model,
            max_requests=max_requests,
            max_input_tokens=max_input,
            max_output_tokens=max_output,
            max_cost_usd=max_cost,
            prompt_price_per_token=snapshot.prompt_price_per_token,
            output_price_per_token=snapshot.output_price_per_token,
            wire_model=(
                snapshot.routed_model_identity.split("/", 1)[1]
                if provider == "deepseek" and "/" in snapshot.routed_model_identity
                else snapshot.routed_model_identity
            ),
            upstream_model=upstream_model,
            additional_cost_per_request=snapshot.additional_cost_per_request,
            timeout_seconds=float(getattr(capability, "timeout_seconds", 120)),
        ),
        eligibility=eligibility,
        provider_base_url=provider_base_url,
        durable_reserver=reserve_request,
    ), None


def _fresh_capacity_event(payload: dict[str, object], now: datetime) -> bool:
    try:
        observed = datetime.fromisoformat(str(payload["observed_at"]))
        expires = datetime.fromisoformat(str(payload["expires_at"]))
    except (KeyError, TypeError, ValueError):
        return False
    return (
        observed.tzinfo is not None
        and expires.tzinfo is not None
        and observed <= now
        and now - observed <= timedelta(seconds=60)
        and expires > now
        and expires - observed <= timedelta(seconds=60)
    )
