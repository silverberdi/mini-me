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


@pytest.mark.asyncio
async def test_validating_assesses_complexity_without_parallel_proposal_feasibility_gate(tmp_path: Path):
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun
    from tests.conftest import InMemoryPersistenceUnitOfWork, setup_managed_repository_fixture

    import subprocess

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    managed_root = tmp_path / "worktrees"
    managed_root.mkdir()
    worktree = tmp_path / "worktree"
    change_name = "req-103-complexity-only"
    change_dir = worktree / "openspec" / "changes" / change_name
    change_dir.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=worktree, check=True, capture_output=True)
    (change_dir / "proposal.md").write_text("# Proposal\n", encoding="utf-8")
    (change_dir / "design.md").write_text("# Design\n", encoding="utf-8")
    (change_dir / "tasks.md").write_text("- [ ] 1.1 Write inventory\n", encoding="utf-8")
    specs_dir = change_dir / "specs"
    specs_dir.mkdir()
    (specs_dir / "spec.md").write_text("## Scenario: Inventory\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=worktree, check=True, capture_output=True)

    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow,
        "proj-1",
        repo_dir,
        managed_root,
        canonical_repository_identity="github.com/org/proj-1",
    )
    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="a" * 40,
        current_stage=OrchestrationStage.VALIDATING,
        resumable_stage=OrchestrationStage.VALIDATING,
        stop_details={
            "issue_number": 103,
            "issue_title": "Inventory",
            "request_normalization": {"normalized_body": "Inventory body"},
        },
    )
    uow.orchestration_runs.save(run)

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        worktree_manager=MagicMock(),
        github_adapter=MagicMock(),
        agent_runner=MagicMock(),
        openspec_adapter=MagicMock(),
    )
    coordinator.worktree_manager.get_active_worktree = MagicMock(return_value=MagicMock(path=worktree))
    coordinator.worktree_manager.create_request_worktree = AsyncMock(
        return_value=MagicMock(path=worktree, branch="feature/req-103")
    )
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "PASS", "pending": []}
    )
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "PASS", "stderr": ""}
    )
    coordinator._get_git_head_sha = AsyncMock(return_value="b" * 40)
    coordinator.agent_runner.resolve_workflow = MagicMock(
        return_value=MagicMock(dispatch_command="opsx apply")
    )
    coordinator.agent_runner.run = AsyncMock(
        side_effect=[
            AgentExecutionResult(
                stdout=['{"complexity": "low", "evidence": "Docs inventory only"}'],
                stderr=[],
                exit_code=0,
                timed_out=False,
                duration_ms=10,
                final_response='{"complexity": "low", "evidence": "Docs inventory only"}',
                final_response_status="COMPLETE",
            ),
            AgentExecutionResult(
                stdout=["applied"],
                stderr=[],
                exit_code=0,
                timed_out=False,
                duration_ms=10,
                final_response="applied",
                final_response_status="COMPLETE",
            ),
        ]
    )

    result = await coordinator.execute_project_request("proj-1")

    saved_run = uow.orchestration_runs.get_by_id(run.run_id)
    assert result.status != "HUMAN_REQUIRED", result.message
    assert saved_run is not None
    assert saved_run.stop_details.get("complexity") == "low", (result.status, result.message, saved_run.stop_details)
    assert saved_run.stop_details.get("current_human_gate") is None


@pytest.mark.asyncio
async def test_proposal_review_approval_does_not_block_on_feasibility_revalidation(tmp_path: Path):
    import subprocess
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun
    from tests.conftest import InMemoryPersistenceUnitOfWork, setup_managed_repository_fixture

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    managed_root = tmp_path / "worktrees"
    managed_root.mkdir()
    worktree = tmp_path / "worktree"
    change_name = "req-104-review-no-revalidation"
    change_dir = worktree / "openspec" / "changes" / change_name
    change_dir.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=worktree, check=True, capture_output=True)
    (change_dir / "proposal.md").write_text("# Proposal\n", encoding="utf-8")
    (change_dir / "design.md").write_text("# Design\n", encoding="utf-8")
    (change_dir / "tasks.md").write_text("- [ ] 1.1 Write inventory\n", encoding="utf-8")
    specs_dir = change_dir / "specs"
    specs_dir.mkdir()
    (specs_dir / "spec.md").write_text("## Scenario: Inventory\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=worktree, check=True, capture_output=True)

    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow,
        "proj-1",
        repo_dir,
        managed_root,
        canonical_repository_identity="github.com/org/proj-1",
    )
    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="a" * 40,
        current_stage=OrchestrationStage.PROPOSAL_REVIEW,
        resumable_stage=OrchestrationStage.PROPOSAL_REVIEW,
        stop_details={
            "issue_number": 104,
            "issue_title": "High complexity inventory",
            "complexity": "high",
            "complexity_assessment": {
                "status": "VALID",
                "structured_output": '{"complexity": "high", "evidence": "Complex"}',
            },
            "request_normalization": {"normalized_body": "Inventory body"},
        },
    )
    uow.orchestration_runs.save(run)

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        worktree_manager=MagicMock(),
        github_adapter=MagicMock(),
        agent_runner=MagicMock(),
        openspec_adapter=MagicMock(),
    )
    coordinator._rebase_complexity_assessment_hashes = MagicMock(
        side_effect=AssertionError("parallel feasibility revalidation must not run")
    )
    coordinator.worktree_manager.get_active_worktree = MagicMock(return_value=MagicMock(path=worktree))
    coordinator.worktree_manager.create_request_worktree = AsyncMock(
        return_value=MagicMock(path=worktree, branch="feature/req-104")
    )
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "PASS", "pending": []}
    )
    coordinator._run_proposal_review = AsyncMock(
        return_value={
            "status": "approved",
            "verdict": "READY_TO_MERGE",
            "findings": [],
            "summary": "LGTM",
        }
    )
    coordinator._run_apply = AsyncMock(
        return_value={"status": "PAUSED", "message": "apply stopped in test"}
    )

    result = await coordinator.execute_project_request("proj-1")

    saved_run = uow.orchestration_runs.get_by_id(run.run_id)
    assert result.status != "HUMAN_REQUIRED", result.message
    assert saved_run is not None
    assert saved_run.stop_details["proposal_review"]["status"] == "approved"
    assert saved_run.stop_details["proposal_review"]["verdict"] == "READY_TO_MERGE"
    coordinator._rebase_complexity_assessment_hashes.assert_not_called()
    coordinator._run_apply.assert_awaited_once()


def test_invocation_identity_uses_selected_role_profile_without_guessing_missing_fields():
    from types import SimpleNamespace

    run = SimpleNamespace(project_id="project-1")
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(), github_adapter=MagicMock(), worktree_manager=MagicMock(), agent_runner=MagicMock(),
    )
    uow = SimpleNamespace(projects=SimpleNamespace(get_by_id=lambda _project_id: SimpleNamespace(
        agent_profiles={
            "execution": {"agent_id": "codex", "provider_id": "openai", "model_id": "gpt-5"}
        }
    )))

    identity = coordinator._stage_execution_identity(uow, run, "execution")

    assert identity == {
        "execution_role": "execution",
        "provider_id": "openai",
        "model_id": "gpt-5",
    }


def test_invocation_identity_leaves_unobserved_profile_fields_absent():
    from types import SimpleNamespace

    run = SimpleNamespace(project_id="project-1")
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(), github_adapter=MagicMock(), worktree_manager=MagicMock(), agent_runner=MagicMock(),
    )
    uow = SimpleNamespace(projects=SimpleNamespace(get_by_id=lambda _project_id: SimpleNamespace(
        agent_profiles={"thinking": {"agent_id": "codex"}}
    )))

    assert coordinator._stage_execution_identity(uow, run, "thinking") == {
        "execution_role": "thinking",
        "provider_id": "codex",
    }


def test_apply_runner_resolution_updates_started_invocation_identity():
    from types import SimpleNamespace
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationStageEvent
    from minime.services.orchestration_coordinator import StageInvocation

    event = OrchestrationStageEvent(
        run_id="run-1",
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_STARTED",
        evidence_references={
            "attempt_id": "attempt-1",
            "execution_role": "execution",
            "provider_id": "openai",
            "model_id": "primary-model",
        },
    )

    class Events:
        def list_by_run(self, run_id):
            assert run_id == "run-1"
            return [event]

        def update_evidence(self, event_id, evidence):
            assert event_id == event.event_id
            event.evidence_references = evidence

    uow = SimpleNamespace(orchestration_stage_events=Events(), commit=MagicMock())
    run = SimpleNamespace(run_id="run-1")
    invocation = StageInvocation(
        attempt_id="attempt-1", claim=None, claim_key="claim", candidate={},
        recovery_count=0, started_monotonic=0.0,
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(), github_adapter=MagicMock(),
        worktree_manager=MagicMock(), agent_runner=MagicMock(),
    )

    coordinator._observe_stage_execution_identity(uow, run, invocation)({
        "provider_id": "anthropic",
        "model_id": "fallback-model",
        "profile_used": "fallback",
    })

    assert event.evidence_references["provider_id"] == "anthropic"
    assert event.evidence_references["model_id"] == "fallback-model"
    assert event.evidence_references["profile_used"] == "fallback"
    uow.commit.assert_called_once()

    event.evidence_references.update({
        "provider_id": "openai",
        "model_id": "primary-model",
    })
    coordinator._observe_stage_execution_identity(uow, run, invocation)({
        "provider_id": None,
        "model_id": None,
        "profile_used": None,
    })
    assert event.evidence_references["provider_id"] == "openai"
    assert event.evidence_references["model_id"] == "primary-model"
