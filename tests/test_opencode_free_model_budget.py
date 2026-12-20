"""Unit tests for zero-cost (:free) OpenRouter model budget gating."""

from __future__ import annotations

import json
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from minime.domain.models import OpenRouterPricingSnapshot, utc_now
from minime.services.budget_service import BudgetService
from minime.services.opencode_budget import OpenCodeBudgetGate, OpenCodeStageBudget


@pytest.mark.asyncio
async def test_opencode_budget_allows_zero_cost_free_model() -> None:
    budget = OpenCodeStageBudget(
        reservation_id="res-free-1",
        canonical_model="openrouter/nvidia/nemotron-3-ultra-550b-a55b:free",
        max_requests=5,
        max_input_tokens=10_000,
        max_output_tokens=4_000,
        max_cost_usd=Decimal("0"),
        prompt_price_per_token=Decimal("0"),
        output_price_per_token=Decimal("0"),
        additional_cost_per_request=Decimal("0"),
    )
    proxy = OpenCodeBudgetGate(budget)
    body = json.dumps(
        {
            "model": "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free",
            "max_tokens": 512,
            "messages": [{"role": "user", "content": "hola"}],
        }
    ).encode("utf-8")

    decision, payload = await proxy.reserve_before_send(body)

    assert decision.allowed is True
    assert decision.reason == "RESERVED_BEFORE_SEND"
    assert decision.reserved_cost_usd == Decimal("0")
    assert payload is not None


@pytest.mark.asyncio
async def test_opencode_budget_still_rejects_negative_price() -> None:
    budget = OpenCodeStageBudget(
        reservation_id="res-neg-1",
        canonical_model="openrouter/nvidia/nemotron-3-ultra-550b-a55b:free",
        max_requests=5,
        max_input_tokens=10_000,
        max_output_tokens=4_000,
        max_cost_usd=Decimal("0"),
        prompt_price_per_token=Decimal("-0.0001"),
        output_price_per_token=Decimal("0"),
        additional_cost_per_request=Decimal("0"),
    )
    proxy = OpenCodeBudgetGate(budget)
    body = json.dumps(
        {
            "model": "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free",
            "max_tokens": 512,
        }
    ).encode("utf-8")

    decision, payload = await proxy.reserve_before_send(body)

    assert decision.allowed is False
    assert decision.reason == "VERIFIED_PRICE_INVALID"
    assert payload is None


def test_budget_service_allows_zero_cost_review_model() -> None:
    snapshot = OpenRouterPricingSnapshot(
        id="snap-free-1",
        provider="deepseek",
        account_fingerprint="acct-1",
        canonical_model_identity="deepseek-chat:free",
        routed_model_identity="deepseek-chat:free",
        billing_origin="deepseek",
        source="deepseek_official_pricing",
        currency="USD",
        prompt_price_per_token=Decimal("0"),
        output_price_per_token=Decimal("0"),
        additional_cost_per_request=Decimal("0"),
        observed_at=utc_now(),
    )
    uow = MagicMock()
    uow.pricing_snapshots.get_by_id.return_value = snapshot
    uow.budget_reservations.get_by_idempotency_key.return_value = None
    uow.budget_reservations.list_for_project.return_value = []
    service = BudgetService(uow=uow)

    reservation, err = service.reserve_review_budget(
        project_id="picas-fijas",
        job_id="job-1",
        run_id="run-1",
        change_id="chg-1",
        provider="deepseek",
        account_fingerprint="acct-1",
        model="deepseek-chat:free",
        billing_origin="deepseek",
        stage="CONTRACT_REVIEW",
        prompt_token_upper_bound=1000,
        max_output_tokens=500,
        pricing_snapshot_id="snap-free-1",
        idempotency_key="idem-free-1",
        maximum_stage_usd=Decimal("1"),
        maximum_combined_usd=Decimal("5"),
    )

    assert err is None
    assert reservation is not None
    assert reservation.reserved_amount_usd == Decimal("0")
