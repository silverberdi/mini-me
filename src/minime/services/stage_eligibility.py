"""Shared fail-closed decision for dispatching one configured project stage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

STAGE_CAPACITY_TTL = timedelta(seconds=60)


@dataclass(frozen=True)
class StageExecutionIdentity:
    role: str
    harness: str
    billing_provider: str
    billing_account: str
    canonical_model: str
    quota_scope: str


@dataclass(frozen=True)
class StageEligibilityResult:
    eligible: bool
    reason: str | None
    identity: StageExecutionIdentity
    capacity_observed_at: datetime | None
    budget_reservation_id: str | None


def evaluate_stage_eligibility(
    *,
    identity: StageExecutionIdentity,
    supported_stages: frozenset[str],
    stage: str,
    authorized: bool,
    provider_healthy: bool,
    capacity_observed_at: datetime | None,
    capacity_identity: StageExecutionIdentity | None,
    budget_authorized: bool,
    budget_reservation_id: str | None,
    now: datetime | None = None,
) -> StageEligibilityResult:
    """Return the same explicit decision for save/dispatch callers.

    Catalog presence is deliberately absent from this contract: callers must
    supply verified stage support, provider health, exact capacity identity,
    operator authorization, and a durable budget reservation.
    """
    current = now or datetime.now(UTC)
    reason: str | None = None
    if not all((identity.role, identity.harness, identity.billing_provider,
                identity.billing_account, identity.canonical_model, identity.quota_scope)):
        reason = "STAGE_EXECUTION_IDENTITY_INCOMPLETE"
    elif stage not in supported_stages:
        reason = "STAGE_CAPABILITY_UNVERIFIED"
    elif not authorized:
        reason = "STAGE_AUTHORIZATION_MISSING"
    elif not provider_healthy:
        reason = "PROVIDER_HEALTH_UNAVAILABLE"
    elif capacity_identity != identity or capacity_observed_at is None:
        reason = "CAPACITY_EVIDENCE_IDENTITY_MISMATCH"
    elif capacity_observed_at.tzinfo is None or not (
        current - STAGE_CAPACITY_TTL <= capacity_observed_at <= current
    ):
        reason = "CAPACITY_EVIDENCE_STALE_OR_INVALID"
    elif not budget_authorized or not budget_reservation_id:
        reason = "AUTHORIZED_BUDGET_RESERVATION_MISSING"
    return StageEligibilityResult(
        eligible=reason is None,
        reason=reason,
        identity=identity,
        capacity_observed_at=capacity_observed_at,
        budget_reservation_id=budget_reservation_id if reason is None else None,
    )
