from types import SimpleNamespace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
from minime.domain.models import ExternalActionResult
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


def _result(sha, status="completed", conclusion="success", name="Backend / PostgreSQL"):
    return ExternalActionResult(
        outcome=ExternalOutcome.SUCCESS,
        source_adapter="github_rest",
        reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
        retry_safety=RetrySafety.SAFE,
        data={
            "head_sha": sha,
            "check_name": name,
            "status": status,
            "conclusion": conclusion,
        },
    )


def _coordinator(result):
    project = SimpleNamespace(
        checks=[
            {
                "name": "postgres-tests",
                "command": "pytest tests/db",
                "uses_test_database": True,
                "pr_ci_check_name": "Backend / PostgreSQL",
            }
        ],
        test_database=object(),
    )
    uow = SimpleNamespace(projects=SimpleNamespace(get_by_id=lambda _: project))
    github = SimpleNamespace(get_check_run_status=MagicMock(return_value=result))
    return NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=github,
        worktree_manager=MagicMock(),
        agent_runner=MagicMock(),
    ), uow


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "result",
    [
        _result("a" * 40, status="queued", conclusion=None),
        _result("a" * 40, status="completed", conclusion="failure"),
        _result("b" * 40),
    ],
)
async def test_pr_merge_waits_for_missing_pending_failed_or_stale_ci(result):
    coordinator, uow = _coordinator(result)
    run = SimpleNamespace(run_id="run-1", project_id="boxio", stop_details={"pr1_url": "https://github.com/boxio/pull/1"})

    waiting = await coordinator._required_project_ci_before_merge(
        uow,
        run,
        repository="silverberdi/boxio",
        candidate_sha="a" * 40,
    )

    assert waiting is not None
    assert waiting.current_stage.value == "PR1_PENDING"
    assert "Backend / PostgreSQL" in waiting.message
    assert coordinator.github_adapter.get_check_run_status.call_args.kwargs == {
        "repository": "silverberdi/boxio",
        "head_sha": "a" * 40,
        "check_name": "Backend / PostgreSQL",
    }


@pytest.mark.asyncio
async def test_pr_merge_advances_only_after_exact_sha_check_success():
    coordinator, uow = _coordinator(_result("a" * 40))
    run = SimpleNamespace(run_id="run-1", project_id="boxio", stop_details={})

    waiting = await coordinator._required_project_ci_before_merge(
        uow,
        run,
        repository="silverberdi/boxio",
        candidate_sha="a" * 40,
    )

    assert waiting is None
