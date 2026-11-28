from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.services.agent_runner import AgentExecutionResult
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


@pytest.mark.asyncio
async def test_run_propose_preflight_precedes_runner_and_blocks_on_failure(tmp_path: Path):
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(), github_adapter=MagicMock(),
        worktree_manager=MagicMock(), agent_runner=MagicMock(),
        openspec_adapter=MagicMock(),
    )
    coordinator.agent_runner.resolve_workflow.return_value = MagicMock(dispatch_command="native propose")
    coordinator.openspec_adapter.prepare_change.return_value = {
        "status": "FAIL", "returncode": 2, "stdout": "", "stderr": "initializer failed",
    }
    coordinator.agent_runner.run = AsyncMock()

    result = await coordinator._run_propose(
        worktree_path=tmp_path, provider="codex", change_name="request-1",
        issue_number=1, issue_title="Request", issue_body="Body",
    )

    assert result["status"] == "FAILED"
    assert "initializer failed" in result["message"]
    coordinator.openspec_adapter.prepare_change.assert_called_once_with(
        "request-1", tmp_path, schema_name=None
    )
    coordinator.agent_runner.run.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_propose_existing_change_dispatches_once_after_preflight(tmp_path: Path):
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(), github_adapter=MagicMock(),
        worktree_manager=MagicMock(), agent_runner=MagicMock(),
        openspec_adapter=MagicMock(),
    )
    coordinator.agent_runner.resolve_workflow.return_value = MagicMock(dispatch_command="native propose")
    coordinator.openspec_adapter.prepare_change.return_value = {"status": "EXISTS", "returncode": 0}
    coordinator.openspec_adapter.planning_status.return_value = {"status": "PASS", "pending": []}
    coordinator.agent_runner.run = AsyncMock(return_value=AgentExecutionResult(
        exit_code=0, timed_out=False, stdout=["done"], stderr=[], duration_ms=1,
        final_response="done", final_response_status="COMPLETE",
    ))

    result = await coordinator._run_propose(
        worktree_path=tmp_path, provider="codex", change_name="request-1",
        issue_number=1, issue_title="Request", issue_body="Body",
    )

    assert result["status"] == "READY_TO_VALIDATE"
    coordinator.openspec_adapter.prepare_change.assert_called_once()
    coordinator.agent_runner.run.assert_awaited_once()
