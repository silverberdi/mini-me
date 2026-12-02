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


def test_route_automated_test_failure_bounds_retries_and_preserves_diagnostic_header():
    from types import SimpleNamespace
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun

    run = OrchestrationRun(
        project_id="pilopia-api",
        change_name="req-1",
        base_sha="a" * 40,
        current_stage=OrchestrationStage.RUNNING_TESTS,
    )
    uow = MagicMock()
    uow.projects.get_by_id.return_value = SimpleNamespace(
        project_id="pilopia-api",
        execution_policy={"max_correction_attempts": 1},
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=MagicMock(),
        openspec_adapter=MagicMock(),
    )

    long_evidence = "No supported test harness detected.\nChanged files: " + ", ".join(
        f"dir/file_{i}.md" for i in range(400)
    )
    first = coordinator._route_automated_test_failure(uow, run, long_evidence)
    assert first.status == "RUNNING"
    assert first.current_stage == OrchestrationStage.IMPLEMENTING
    assert "No supported test harness detected." in run.stop_details["pending_corrections"][0]["expected_correction"]

    second = coordinator._route_automated_test_failure(uow, run, long_evidence)
    assert second.status == "HUMAN_REQUIRED"
    assert run.stop_details.get("apply_escalated") is True
    assert "Automated candidate tests failed after 1 correction attempt(s)" in second.message


@pytest.mark.asyncio
async def test_run_automated_tests_defers_no_harness_detected_to_verify(tmp_path: Path):
    import subprocess
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "README.md").write_text("# Init\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "inventory.md").write_text("# Inventory\n", encoding="utf-8")

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=MagicMock(),
        openspec_adapter=MagicMock(),
    )
    ok, evidence = await coordinator._run_automated_tests(tmp_path, "main")
    assert ok is True
    assert "NO_HARNESS_DETECTED" in evidence
    assert "OpenSpec Verify" in evidence


def test_route_automated_test_failure_distinguishes_non_browser_checks():
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun

    run = OrchestrationRun(
        project_id="pilopia-api",
        change_name="req-2",
        base_sha="a" * 40,
        current_stage=OrchestrationStage.RUNNING_TESTS,
    )
    uow = MagicMock()
    uow.projects.get_by_id.return_value = None
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=MagicMock(),
        openspec_adapter=MagicMock(),
    )
    res = coordinator._route_automated_test_failure(uow, run, "command: pytest -q\nexit_code: 1\nAssertionError")
    assert res.message == "Automated candidate checks failed; dispatching evidence-based Apply corrections."
    assert run.stop_details["pending_corrections"][0]["location"] == "Candidate automated checks"
