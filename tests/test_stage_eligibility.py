from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from minime.services.stage_eligibility import (
    StageExecutionIdentity,
    evaluate_stage_eligibility,
)


@pytest.fixture
def eligible_inputs():
    now = datetime.now(UTC)
    identity = StageExecutionIdentity(
        role="execution",
        harness="opencode",
        billing_provider="openrouter",
        billing_account="account-fingerprint",
        canonical_model="vendor/model",
        quota_scope="account:model",
    )
    return {
        "identity": identity,
        "supported_stages": frozenset({"APPLY"}),
        "stage": "APPLY",
        "authorized": True,
        "provider_healthy": True,
        "capacity_observed_at": now,
        "capacity_identity": identity,
        "budget_authorized": True,
        "budget_reservation_id": "reservation-1",
        "now": now,
    }


def test_stage_eligibility_retains_distinct_provider_identities(eligible_inputs):
    result = evaluate_stage_eligibility(**eligible_inputs)

    assert result.eligible is True
    assert result.reason is None
    assert result.identity.harness == "opencode"
    assert result.identity.billing_provider == "openrouter"
    assert result.budget_reservation_id == "reservation-1"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"supported_stages": frozenset()}, "STAGE_CAPABILITY_UNVERIFIED"),
        ({"authorized": False}, "STAGE_AUTHORIZATION_MISSING"),
        ({"provider_healthy": False}, "PROVIDER_HEALTH_UNAVAILABLE"),
        ({"capacity_identity": None}, "CAPACITY_EVIDENCE_IDENTITY_MISMATCH"),
        (
            {"capacity_observed_at": datetime.now(UTC) - timedelta(seconds=61)},
            "CAPACITY_EVIDENCE_STALE_OR_INVALID",
        ),
        ({"budget_authorized": False}, "AUTHORIZED_BUDGET_RESERVATION_MISSING"),
    ],
)
def test_stage_eligibility_fails_closed_with_actionable_reason(
    eligible_inputs, overrides, reason
):
    result = evaluate_stage_eligibility(**(eligible_inputs | overrides))

    assert result.eligible is False
    assert result.reason == reason
    assert result.budget_reservation_id is None


@pytest.mark.parametrize("field", ["billing_account", "canonical_model", "quota_scope"])
def test_stage_eligibility_rejects_capacity_from_another_exact_scope(eligible_inputs, field):
    other_scope = replace(eligible_inputs["identity"], **{field: "different-value"})

    result = evaluate_stage_eligibility(
        **(eligible_inputs | {"capacity_identity": other_scope})
    )

    assert result.eligible is False
    assert result.reason == "CAPACITY_EVIDENCE_IDENTITY_MISMATCH"
