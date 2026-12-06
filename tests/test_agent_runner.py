from datetime import UTC, datetime
from decimal import Decimal

from tests.conftest import InMemoryJobLogRepository

from minime.services.agent_runner import AgentExecutionResult, BoundedJobLogCapture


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


def test_bounded_job_log_capture_redacts_truncates_and_deduplicates_streams():
    repository = InMemoryJobLogRepository()
    capture = BoundedJobLogCapture("job-630", repository)

    saved = capture.flush(
        "prefix " + ("x" * 20_000) + " token=super-secret",
        "stderr token=super-secret",
    )

    assert saved == 2
    logs = repository.list_by_job("job-630")
    assert {log.stream for log in logs} == {"stdout", "stderr"}
    assert all(len(log.message) <= capture.MAX_MESSAGE_CHARS for log in logs)
    assert all("super-secret" not in log.message for log in logs)
    assert (
        capture.flush(
            "prefix " + ("x" * 20_000) + " token=super-secret",
            "stderr token=super-secret",
        )
        == 0
    )
