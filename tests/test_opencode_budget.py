import asyncio
import json
from decimal import Decimal

import pytest

from minime.services.opencode_budget import OpenCodeBudgetGate, OpenCodeStageBudget


def make_gate(*, max_requests=2, max_input=10_000, max_output=10, max_cost="1"):
    return OpenCodeBudgetGate(
        OpenCodeStageBudget(
            reservation_id="reservation-stage-1",
            canonical_model="vendor/model",
            max_requests=max_requests,
            max_input_tokens=max_input,
            max_output_tokens=max_output,
            max_cost_usd=Decimal(max_cost),
            prompt_price_per_token=Decimal("0.000001"),
            output_price_per_token=Decimal("0.000002"),
        )
    )


@pytest.mark.asyncio
async def test_tool_continuation_and_retry_share_one_pre_send_budget():
    gate = make_gate(max_requests=3, max_output=20, max_cost="0.0003")
    forwarded = []

    async def sender(payload):
        forwarded.append(payload)
        return b"ok"

    def request(message):
        return json.dumps(
            {"model": "vendor/model", "messages": [{"role": "user", "content": message}],
             "max_tokens": 4}
        ).encode()

    decisions = [
        await gate.forward(request("initial"), sender),
        await gate.forward(request("tool continuation"), sender),
        await gate.forward(request("retry"), sender),
    ]

    assert [decision.allowed for decision, _ in decisions] == [True, True, False]
    assert decisions[2][0].reason == "USD_LIMIT_EXCEEDED"
    assert len(forwarded) == 2


@pytest.mark.asyncio
async def test_missing_output_bound_is_rejected_without_forwarding():
    gate = make_gate()
    sent = False

    async def sender(_payload):
        nonlocal sent
        sent = True
        return b"ok"

    decision, response = await gate.forward(
        json.dumps({"model": "vendor/model", "messages": []}).encode(), sender
    )

    assert decision.allowed is False
    assert decision.reason == "OUTPUT_TOKEN_BOUND_MISSING"
    assert response is None
    assert sent is False


@pytest.mark.asyncio
async def test_concurrent_requests_cannot_overreserve_request_limit():
    gate = make_gate(max_requests=1)
    sent = 0

    async def sender(_payload):
        nonlocal sent
        sent += 1
        await asyncio.sleep(0)
        return b"ok"

    body = json.dumps(
        {"model": "vendor/model", "messages": [], "max_tokens": 1}
    ).encode()
    results = await asyncio.gather(*(gate.forward(body, sender) for _ in range(2)))

    assert sum(decision.allowed for decision, _ in results) == 1
    assert sent == 1


@pytest.mark.asyncio
async def test_provider_budget_allows_over_pilot_amount_without_operator_caps():
    gate = make_gate(
        max_requests=None, max_input=None, max_output=None, max_cost="1.00"
    )
    sent = []

    async def sender(payload):
        sent.append(payload)
        return b"ok"

    body = json.dumps({
        "model": "vendor/model",
        "messages": [{"role": "user", "content": "x"}],
        "max_tokens": 50_000,
    }).encode()
    decision, _ = await gate.forward(body, sender)

    assert decision.allowed is True
    assert decision.reserved_cost_usd > Decimal("0.10")
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_explicit_operator_cost_limit_still_blocks_before_send():
    gate = make_gate(
        max_requests=None, max_input=None, max_output=None, max_cost="0.10"
    )
    sent = []

    async def sender(payload):
        sent.append(payload)
        return b"ok"

    body = json.dumps({
        "model": "vendor/model",
        "messages": [{"role": "user", "content": "x"}],
        "max_tokens": 50_000,
    }).encode()
    decision, _ = await gate.forward(body, sender)

    assert decision.allowed is False
    assert decision.reason == "USD_LIMIT_EXCEEDED"
    assert sent == []
