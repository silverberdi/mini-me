from decimal import Decimal
from datetime import UTC, datetime

from minime.services.agent_runner import AgentExecutionResult


def test_agent_execution_result_carries_observed_provider_usage_contract():
    result = AgentExecutionResult(
        exit_code=0,
        timed_out=False,
        stdout=["COMPLETE"],
        stderr=[],
        duration_ms=12,
        provider_used="openrouter",
        model_used="openrouter/deepseek/deepseek-r1",
        observed_cost_usd=Decimal("0.0042"),
        usage_identity="usage:deterministic",
        observed_at=datetime(2026, 11, 28, 10, 0, tzinfo=UTC),
        cost_provider="openrouter",
        cost_model="openrouter/deepseek/deepseek-r1",
        prompt_tokens=120,
        completion_tokens=30,
        total_tokens=150,
    )

    assert result.observed_cost_usd == Decimal("0.0042")
    assert result.usage_identity == "usage:deterministic"
    assert result.prompt_tokens + result.completion_tokens == result.total_tokens

