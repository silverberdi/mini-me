from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from tests.conftest import InMemoryPersistenceUnitOfWork, setup_managed_repository_fixture

from minime.domain.enums import OrchestrationStage
from minime.domain.models import ExternalActionResult, OrchestrationRun
from minime.services.agent_runner import AgentExecutionResult, AgentWorkflowHandoff, CliAgentRunner
from minime.services.orchestration_coordinator import (
    ComplexityAssessment,
    NativeOrchestrationCoordinator,
)
from minime.services.proposal_publication_service import ProposalPublicationService
from minime.services.worktree_manager import WorktreeInfo, WorktreeManager


def test_proposal_publication_is_injected_as_informational_lifecycle_dependency():
    publisher = ProposalPublicationService()
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=None,
        worktree_manager=MagicMock(),
        agent_runner=MagicMock(),
        proposal_publisher=publisher,
    )
    assert coordinator.proposal_publisher is publisher
    assert not hasattr(coordinator.proposal_publisher, "apply")


@pytest.fixture
def mock_env(tmp_path: Path):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    managed_root = tmp_path / "worktrees"
    managed_root.mkdir()

    # Create dummy workflow files in worktree
    agent_dir = repo_dir / ".agent" / "workflows"
    agent_dir.mkdir(parents=True)
    for op in [
        "opsx-explore.md",
        "opsx-propose.md",
        "opsx-continue.md",
        "opsx-apply.md",
        "opsx-verify.md",
        "opsx-sync.md",
        "opsx-archive.md",
    ]:
        (agent_dir / op).write_text(f"# {op}")

    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow,
        "proj-1",
        repo_dir,
        managed_root,
        canonical_repository_identity="github.com/org/proj-1",
    )

    from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
    from minime.domain.models import ExternalActionResult

    github_mock = MagicMock()

    def mock_list_issues(repo, state="open", limit=None):
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="github",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=[
                {
                    "number": 101,
                    "title": "Add caching layer",
                    "body": "We need redis caching layer",
                    "labels": [{"name": "backend"}],
                    "created_at": "2026-10-20T10:00:00Z",
                    "updated_at": "2026-10-20T10:00:00Z",
                    "html_url": "https://github.com/org/proj-1/issues/101",
                }
            ],
        )

    github_mock.list_issues.side_effect = mock_list_issues

    wt_manager = WorktreeManager(repo_dir, uow=uow)
    wt_manager.create_request_worktree = AsyncMock(
        return_value=WorktreeInfo(
            path=repo_dir, branch_name="request-101-add-caching-layer", base_sha="abc1234"
        )
    )
    wt_manager.create_documentation_worktree = AsyncMock(
        return_value=WorktreeInfo(
            path=repo_dir, branch_name="doc-close-101-add-caching-layer", base_sha="def5678"
        )
    )

    agent_runner = CliAgentRunner()

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=github_mock,
        worktree_manager=wt_manager,
        agent_runner=agent_runner,
    )
    return coordinator, uow, github_mock, repo_dir


@pytest.mark.asyncio
async def test_propose_lifecycle_explore_and_propose(mock_env):
    coordinator, uow, github_mock, repo_dir = mock_env

    # Configure runner to create proposal artifacts on propose dispatch
    async def mock_agent_run(worktree_path, prompt_context, **kwargs):
        from minime.services.agent_runner import AgentExecutionResult

        if "Execute official OpenSpec Propose" in prompt_context:
            change_dir = worktree_path / "openspec" / "changes" / "req-101-add-caching-layer"
            change_dir.mkdir(parents=True, exist_ok=True)
            (change_dir / "proposal.md").write_text("# Proposal\nAdd caching layer")
            (change_dir / "tasks.md").write_text("## Tasks\n- [ ] 1.1 Add caching")
            specs_dir = change_dir / "specs" / "feature"
            specs_dir.mkdir(parents=True, exist_ok=True)
            (specs_dir / "spec.md").write_text("## Spec\nCaching spec")
        return AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=[
                "READY_TO_PROPOSE"
                if "Execute official OpenSpec Explore" in prompt_context
                else "Done"
            ],
            stderr=[],
            duration_ms=10,
        )

    coordinator.agent_runner.run = AsyncMock(side_effect=mock_agent_run)
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "PASS", "returncode": 0}
    )

    # Test Explore & Propose execution
    result = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    assert result.status in ("COMPLETED", "HUMAN_REQUIRED", "PAUSED")
    # Verify change artifacts created
    change_dir = repo_dir / "openspec" / "changes" / "req-101-add-caching-layer"
    assert (change_dir / "proposal.md").exists() or (
        repo_dir / "openspec" / "archive" / "req-101-add-caching-layer"
    ).exists()


@pytest.mark.asyncio
async def test_propose_lifecycle_human_required_ambiguity(mock_env):
    coordinator, uow, github_mock, repo_dir = mock_env
    from minime.services.agent_runner import AgentExecutionResult

    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=["HUMAN REQUIRED\n- Opción A\n- Opción B"],
            stderr=[],
            duration_ms=1,
        )
    )
    from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
    from minime.domain.models import ExternalActionResult

    github_mock.list_issues.side_effect = lambda repo, state="open", limit=None: (
        ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="github",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=[
                {
                    "number": 102,
                    "title": "Unclear architectural requirement",
                    "body": "Material ambiguity: HUMAN REQUIRED to choose architecture",
                    "labels": [],
                    "created_at": "2026-10-20T10:00:00Z",
                    "updated_at": "2026-10-20T10:00:00Z",
                    "html_url": "https://github.com/org/proj-1/issues/102",
                }
            ],
        )
    )

    result = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    assert result.status == "HUMAN_REQUIRED"
    assert result.current_stage == OrchestrationStage.EXPLORING
    assert result.human_payload is not None
    assert "pregunta" in result.human_payload.get(
        "question", ""
    ).lower() or "¿" in result.human_payload.get("question", "")


@pytest.mark.asyncio
async def test_complexity_evaluation_uses_structured_agent_result(mock_env):
    coordinator, _, _, _ = mock_env
    from minime.services.agent_runner import AgentExecutionResult

    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=['{"complexity":"high","evidence":"cross-cutting architectural impact"}'],
            stderr=[],
            duration_ms=1,
        )
    )
    result = await coordinator._assess_complexity(
        mock_env[3], "antigravity", "Small typo", "breaking migration words", "proj-1"
    )
    assert result.status == "VALID"
    assert result.complexity == "high"


@pytest.mark.asyncio
async def test_partial_propose_requires_one_use_authorization_and_continues_natively(mock_env):
    coordinator, uow, _, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    change_dir = repo_dir / "openspec" / "changes" / change_name
    (change_dir / "specs" / "feature").mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Existing proposal")
    (change_dir / "specs" / "feature" / "spec.md").write_text("# Existing spec")
    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="abc1234",
        current_stage=OrchestrationStage.PROPOSING,
        resumable_stage=OrchestrationStage.PROPOSING,
        stop_details={
            "issue_number": 101,
            "issue_title": "Add caching layer",
            "request_normalization": {"normalized_body": "We need redis caching layer"},
        },
    )
    uow.orchestration_runs.save(run)

    async def continue_agent(**kwargs):
        (change_dir / "design.md").write_text("# Design")
        (change_dir / "tasks.md").write_text("# Tasks")
        return AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=["Done"],
            stderr=[],
            duration_ms=10,
        )

    coordinator.agent_runner.run = AsyncMock(side_effect=continue_agent)
    coordinator.max_correction_attempts = 0
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "FAIL", "stderr": "test stops before classification"}
    )

    blocked = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert blocked.status == "PAUSED"
    assert "authorization" in blocked.message
    persisted_hold = uow.orchestration_runs.get_by_id(run.run_id).stop_details["recovery_hold"]
    assert persisted_hold["stage"] == "propose"
    assert persisted_hold["attempt_id"] is None
    assert persisted_hold["action"]
    coordinator.agent_runner.run.assert_not_awaited()

    authorization_id = "propose-recovery-1"
    assert coordinator.register_recovery_authorization(
        project_id="proj-1",
        run_id=run.run_id,
        authorization_reference=authorization_id,
        actor_identity="operator@example.com",
        source_interface="test",
        issue_number=101,
        provider="antigravity",
        prior_attempt_id=None,
        stage="propose",
    )
    resumed = await coordinator.execute_project_request(
        "proj-1",
        propose_recovery_authorization_id=authorization_id,
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert resumed.status == "PAUSED"
    assert coordinator.agent_runner.run.await_count == 1
    prompt = coordinator.agent_runner.run.await_args.kwargs["prompt_context"]
    assert "OpenSpec Propose" in prompt
    assert "/opsx-propose req-101-add-caching-layer" in prompt
    persisted = uow.orchestration_runs.get_by_id(run.run_id)
    assert persisted is not None
    assert uow.operator_actions.get_by_request_id(authorization_id).status.value == "COMPLETED"
@pytest.mark.asyncio
async def test_resume_validating_reuses_existing_proposal_without_propose(mock_env):
    coordinator, uow, _, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    change_dir = repo_dir / "openspec" / "changes" / change_name
    (change_dir / "specs" / "feature").mkdir(parents=True)
    for name in ("proposal.md", "design.md", "tasks.md"):
        (change_dir / name).write_text("# existing")
    (change_dir / "specs" / "feature" / "spec.md").write_text("# existing")
    codex_skill = repo_dir / ".agents" / "skills" / "openspec-propose"
    codex_skill.mkdir(parents=True)
    (codex_skill / "SKILL.md").write_text("native")
    uow.orchestration_runs.save(
        OrchestrationRun(
            project_id="proj-1",
            change_name=change_name,
            base_sha="abc1234",
            current_stage=OrchestrationStage.VALIDATING,
            resumable_stage=OrchestrationStage.VALIDATING,
        )
    )
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "PASS", "returncode": 0}
    )
    coordinator._run_propose = AsyncMock(side_effect=AssertionError("propose must not repeat"))
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=['{"complexity":"low","evidence":"one focused change"}'],
            stderr=[],
            duration_ms=1,
        )
    )
    coordinator._run_apply = AsyncMock(return_value=False)

    result = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    assert result.status == "PAUSED"
    coordinator._run_propose.assert_not_awaited()
    assert uow.orchestration_runs.list_runs(project_id="proj-1")[0].run_id


@pytest.mark.asyncio
async def test_explore_failed_blocks_propose(mock_env):
    coordinator, _, _, _ = mock_env
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=2,
            timed_out=False,
            stdout=[],
            stderr=["explore failed"],
            duration_ms=1,
        )
    )
    coordinator._run_propose = AsyncMock(
        side_effect=AssertionError("failed Explore must block Propose")
    )

    result = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    assert result.status == "PAUSED"
    assert result.current_stage == OrchestrationStage.EXPLORING
    coordinator._run_propose.assert_not_awaited()


@pytest.mark.asyncio
async def test_complexity_uses_response_channel_and_ignores_diagnostics(mock_env):
    coordinator, _, _, repo_dir = mock_env
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=['{"complexity":"moderate","evidence":"bounded change"}'],
            stderr=["Codex session metadata and progress output"],
            duration_ms=1,
        )
    )

    result = await coordinator._assess_complexity(
        repo_dir, "antigravity", "Issue", "Body", "proj-1"
    )

    assert result.status == "VALID"
    assert result.complexity == "moderate"
    assert result.diagnostic_output == "Codex session metadata and progress output"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stdout,expected",
    [
        (
            '{"complexity":"low","evidence":"one"}\n{"complexity":"high","evidence":"two"}',
            "INVALID_OUTPUT",
        ),
        ('session log {"complexity":"low","evidence":"incidental"}', "INVALID_OUTPUT"),
    ],
)
async def test_complexity_rejects_ambiguous_response_channel(mock_env, stdout, expected):
    coordinator, _, _, repo_dir = mock_env
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=stdout.splitlines(),
            stderr=[],
            duration_ms=1,
        )
    )

    result = await coordinator._assess_complexity(
        repo_dir, "antigravity", "Issue", "Body", "proj-1"
    )

    assert result.status == expected


@pytest.mark.asyncio
async def test_complexity_accepts_structured_response_when_diagnostics_truncated(mock_env):
    coordinator, _, _, repo_dir = mock_env
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=['{"complexity":"moderate","evidence":"bounded change"}'],
            stderr=[],
            duration_ms=1,
            structured_output=['{"complexity":"moderate","evidence":"bounded change"}'],
            diagnostic_output=["diagnostic output was truncated"],
            output_truncated=True,
        )
    )

    result = await coordinator._assess_complexity(
        repo_dir, "antigravity", "Issue", "Body", "proj-1"
    )

    assert result.status == "VALID"
    assert result.complexity == "moderate"


def test_persisted_recovery_requires_explicit_channels_and_accepts_one_valid_message():
    recovered = NativeOrchestrationCoordinator._recover_persisted_complexity(
        {
            "exit_code": 0,
            "output_truncated": False,
            "structured_output": '{"complexity":"low","evidence":"one focused change"}',
            "diagnostic_output": "Codex session banner",
            "output": "combined sanitized output",
            "attempt_id": "attempt-1",
            "artifact_hashes": {"proposal.md": "hash"},
            "context_hashes": {"issue": "hash", "run": "hash"},
        }
    )
    assert recovered is not None
    assert recovered.complexity == "low"
    assert (
        NativeOrchestrationCoordinator._recover_persisted_complexity(
            {
                "exit_code": 0,
                "structured_output": '{"complexity":"low","evidence":"one"}',
                "diagnostic_output": "",
            }
        )
        is None
    )


def test_valid_classification_is_not_reused_after_artifact_hash_change():
    run = OrchestrationRun(
        project_id="proj-1",
        change_name="req-101-add-caching-layer",
        base_sha="abc1234",
        stop_details={
            "complexity_assessment": {
                "status": "VALID",
                "complexity": "low",
                "evidence": "one",
                "artifact_hashes": {"proposal.md": "old"},
                "context_hashes": {"issue": "issue", "run": "run"},
            }
        },
    )

    assert (
        NativeOrchestrationCoordinator._stored_complexity_assessment(
            run,
            {"proposal.md": "new"},
            {"issue": "issue", "run": "run"},
        )
        is None
    )


@pytest.mark.asyncio
async def test_explore_checkpoint_survives_reentry_without_paid_repeat(mock_env):
    coordinator, uow, _, repo_dir = mock_env
    real_wf = coordinator.agent_runner.resolve_workflow(
        worktree_path=repo_dir,
        provider="antigravity",
        operation="explore",
        change_name="issue-101",
    )
    answer = "READY_TO_PROPOSE\nLa aclaración resolvió el gate HUMAN REQUIRED anterior."
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=[answer],
            stderr=[],
            duration_ms=19,
            final_response=answer,
            final_response_status="COMPLETE",
            final_response_source="stdout_text",
            workflow=real_wf,
        )
    )
    coordinator._run_propose = AsyncMock(
        return_value={"status": "FAILED", "message": "Test checkpoint boundary"}
    )
    first = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Autorizado backend mínimo de F5",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert first.status == "PAUSED"
    assert first.current_stage == OrchestrationStage.PROPOSING
    run = uow.orchestration_runs.get_by_id(first.run_id)
    assert run is not None
    checkpoint = run.stop_details["explore_checkpoint"]
    assert checkpoint["status"] == "READY_TO_PROPOSE"
    assert checkpoint["checkpoint_version"] == 2
    assert checkpoint["response_status"] == "COMPLETE"
    assert checkpoint["workflow_sha256"] == real_wf.workflow_sha256
    assert checkpoint["run_id"] == first.run_id
    assert len(checkpoint["response_sha256"]) == 64
    assert checkpoint["duration_ms"] == 19

    # Re-entry into Explore after interruption must not repeat the model.
    run.current_stage = OrchestrationStage.EXPLORING
    run.resumable_stage = OrchestrationStage.EXPLORING
    run.stop_details["request_normalization"] = {"normalized_body": "We need redis caching layer"}
    run.stop_details["resolved_human_gates"] = [
        {"stage": "EXPLORING", "response": "Contrato aprobado con semántica semiabierta"}
    ]
    uow.orchestration_runs.save(run)
    coordinator._run_explore = AsyncMock(
        side_effect=AssertionError("Exploration should reuse its verified checkpoint")
    )
    second = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Autorizado backend mínimo de F5",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert second.run_id == first.run_id
    assert second.status == "PAUSED"
    assert second.current_stage == OrchestrationStage.PROPOSING
    coordinator._run_explore.assert_not_awaited()
    assert coordinator.agent_runner.run.await_count == 1
    persisted = uow.orchestration_runs.get_by_id(first.run_id)
    assert persisted.stop_details["recovery_hold"]["stage"] == "propose"


@pytest.mark.asyncio
async def test_explore_checkpoint_rejects_different_clarification(mock_env):
    coordinator, uow, _, repo_dir = mock_env
    real_wf = coordinator.agent_runner.resolve_workflow(
        worktree_path=repo_dir,
        provider="antigravity",
        operation="explore",
        change_name="issue-101",
    )
    human_answer = "HUMAN REQUIRED\n- Debe decidir un alcance"
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=[human_answer],
            stderr=[],
            duration_ms=11,
            final_response=human_answer,
            final_response_status="COMPLETE",
            final_response_source="stdout_text",
            workflow=real_wf,
        )
    )
    first = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert first.status == "HUMAN_REQUIRED"
    run = uow.orchestration_runs.get_by_id(first.run_id)
    assert run.stop_details["explore_checkpoint"]["status"] == "HUMAN_REQUIRED"

    # An identical reentry returns the durable gate without new inference.
    run.stop_details["request_normalization"] = {"normalized_body": "We need redis caching layer"}
    uow.orchestration_runs.save(run)
    second = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert second.status == "HUMAN_REQUIRED"
    assert second.human_payload == first.human_payload
    assert coordinator.agent_runner.run.await_count == 1

    # A new operator clarification changes the hash: no stale gate reuse.
    coordinator._run_explore = AsyncMock(return_value={"status": "READY_TO_PROPOSE"})
    coordinator._run_propose = AsyncMock(
        return_value={"status": "FAILED", "message": "Boundary stop"}
    )
    third = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Clarificación nueva y material",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert third.current_stage == OrchestrationStage.PROPOSING
    coordinator._run_explore.assert_awaited_once()


@pytest.mark.asyncio
async def test_resolved_explore_checkpoint_accepts_recorded_gate_clarification(mock_env):
    coordinator, uow, _, repo_dir = mock_env
    human_answer = "READY_TO_PROPOSE\nLa aclaración resolvió el gate anterior."
    real_wf = coordinator.agent_runner.resolve_workflow(
        worktree_path=repo_dir,
        provider="antigravity",
        operation="explore",
        change_name="issue-101",
    )
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=[human_answer],
            stderr=[],
            duration_ms=11,
            final_response=human_answer,
            final_response_status="COMPLETE",
            final_response_source="stdout_text",
            workflow=real_wf,
        )
    )
    first = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Contrato inicial",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    run = uow.orchestration_runs.get_by_id(first.run_id)
    assert run is not None

    # This is the durable state after the native human response path cleared
    # the gate, while the checkpoint still carries the original evidence.
    run.stop_details["explore_checkpoint"]["status"] = "RESOLVED"
    run.current_stage = OrchestrationStage.EXPLORING
    run.resumable_stage = OrchestrationStage.EXPLORING
    run.stop_details["request_normalization"] = {"normalized_body": "We need redis caching layer"}
    run.stop_details["resolved_human_gates"] = [
        {"stage": "EXPLORING", "response": "Contrato aprobado con semántica semiabierta"}
    ]
    uow.orchestration_runs.save(run)

    coordinator._run_explore = AsyncMock(side_effect=AssertionError("resolved checkpoint must not re-run Explore"))
    coordinator._run_propose = AsyncMock(
        return_value={"status": "FAILED", "message": "Boundary stop"}
    )
    resumed = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert resumed.status == "PAUSED"
    assert resumed.current_stage == OrchestrationStage.PROPOSING


@pytest.mark.asyncio
async def test_explore_checkpoint_rejects_forged_or_mismatched_workflow_sha(mock_env):
    coordinator, uow, _, repo_dir = mock_env
    real_wf = coordinator.agent_runner.resolve_workflow(
        worktree_path=repo_dir,
        provider="antigravity",
        operation="explore",
        change_name="issue-101",
    )
    answer = "READY_TO_PROPOSE\nLa aclaración resolvió el gate HUMAN REQUIRED anterior."
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=[answer],
            stderr=[],
            duration_ms=19,
            final_response=answer,
            final_response_status="COMPLETE",
            final_response_source="stdout_text",
            workflow=real_wf,
        )
    )
    coordinator._run_propose = AsyncMock(
        return_value={"status": "FAILED", "message": "Test checkpoint boundary"}
    )
    first = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Autorizado backend mínimo de F5",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    run = uow.orchestration_runs.get_by_id(first.run_id)
    assert run is not None
    # Forged 64-char SHA that does not match the worktree's actual workflow file
    run.stop_details["explore_checkpoint"]["workflow_sha256"] = "f" * 64
    run.current_stage = OrchestrationStage.EXPLORING
    run.resumable_stage = OrchestrationStage.EXPLORING
    run.stop_details["request_normalization"] = {"normalized_body": "We need redis caching layer"}
    uow.orchestration_runs.save(run)

    coordinator._run_explore = AsyncMock(
        side_effect=AssertionError("Invalid checkpoint must not re-dispatch Explore")
    )
    rejected = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Autorizado backend mínimo de F5",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert rejected.status == "PAUSED"
    assert rejected.run_id == first.run_id
    assert rejected.current_stage == OrchestrationStage.EXPLORING
    assert "recovery authorization" in rejected.message
    persisted_hold = uow.orchestration_runs.get_by_id(first.run_id).stop_details["recovery_hold"]
    assert persisted_hold["stage"] == "explore"
    assert persisted_hold["attempt_id"]
    assert persisted_hold["action"]
    coordinator._run_explore.assert_not_awaited()
    assert coordinator.agent_runner.run.await_count == 1

    # Even if the persisted SHA is restored, a change in the real native
    # workflow invalidates the checkpoint and must not consume another turn.
    run.stop_details["explore_checkpoint"]["workflow_sha256"] = real_wf.workflow_sha256
    (repo_dir / ".agent" / "workflows" / "opsx-explore.md").write_text(
        "# modified after the checkpoint"
    )
    uow.orchestration_runs.save(run)
    mismatched_workflow = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Autorizado backend mínimo de F5",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert mismatched_workflow.status == "PAUSED"
    coordinator._run_explore.assert_not_awaited()
    assert coordinator.agent_runner.run.await_count == 1

    # Explicit authenticated recovery is Run-bound, one-use and recorded
    # BEFORE another provider invocation. No manual SQL or fabricated checkpoint.
    modified_wf = coordinator.agent_runner.resolve_workflow(
        worktree_path=repo_dir,
        provider="antigravity",
        operation="explore",
        change_name="issue-101",
    )
    coordinator._run_explore = AsyncMock(
        return_value={
            "status": "READY_TO_PROPOSE",
            "execution": AgentExecutionResult(
                exit_code=0,
                timed_out=False,
                stdout=[answer],
                stderr=[],
                duration_ms=10,
                final_response=answer,
                final_response_status="COMPLETE",
                final_response_source="stdout_text",
                workflow=modified_wf,
            ),
        }
    )
    recovery_authorization_id = "explore-recovery-authorization-1"
    prior_attempt_id = run.stop_details["explore_attempt"]["attempt_id"]
    assert coordinator.register_recovery_authorization(
        project_id="proj-1",
        run_id=first.run_id,
        authorization_reference=recovery_authorization_id,
        actor_identity="operator@example.com",
        source_interface="test",
        issue_number=101,
        provider="antigravity",
        prior_attempt_id=prior_attempt_id,
        stage="explore",
    )
    authorized = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Autorizado backend mínimo de F5",
        explore_recovery_authorization_id=recovery_authorization_id,
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert authorized.current_stage == OrchestrationStage.PROPOSING
    coordinator._run_explore.assert_awaited_once()
    consumed = uow.operator_actions.get_by_request_id(recovery_authorization_id)
    assert consumed is not None
    assert consumed.status.value == "COMPLETED"

    # Replaying the same authorization may not spend another provider turn.
    run.current_stage = OrchestrationStage.EXPLORING
    run.resumable_stage = OrchestrationStage.EXPLORING
    run.stop_details["explore_checkpoint"]["workflow_sha256"] = "f" * 64
    uow.orchestration_runs.save(run)
    repeated = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Autorizado backend mínimo de F5",
        explore_recovery_authorization_id=recovery_authorization_id,
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert repeated.status == "PAUSED"
    assert "already been consumed" in repeated.message
    coordinator._run_explore.assert_awaited_once()

    # A historical Explore with no authentic checkpoint must also pause
    # instead of silently repeating a paid agent call.
    run.stop_details.pop("explore_checkpoint")
    uow.orchestration_runs.save(run)
    missing = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Autorizado backend mínimo de F5",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert missing.status == "PAUSED"
    coordinator._run_explore.assert_awaited_once()


@pytest.mark.asyncio
async def test_legacy_explore_run_without_attempt_requires_explicit_recovery(mock_env):
    coordinator, uow, _, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    uow.orchestration_runs.save(
        OrchestrationRun(
            project_id="proj-1",
            change_name=change_name,
            base_sha="abc1234",
            current_stage=OrchestrationStage.EXPLORING,
            resumable_stage=OrchestrationStage.EXPLORING,
            stop_details={
                "issue_number": 101,
                "issue_title": "Add caching layer",
                "request_normalization": {"normalized_body": "We need redis caching layer"},
            },
        )
    )
    real_wf = coordinator.agent_runner.resolve_workflow(
        worktree_path=repo_dir,
        provider="antigravity",
        operation="explore",
        change_name="issue-101",
    )
    answer = "READY_TO_PROPOSE\nLegacy Run recovery was explicitly authorized."
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=[answer],
            stderr=[],
            duration_ms=10,
            final_response=answer,
            final_response_status="COMPLETE",
            final_response_source="stdout_text",
            workflow=real_wf,
        )
    )
    coordinator._run_propose = AsyncMock(
        return_value={"status": "FAILED", "message": "Legacy recovery boundary"}
    )

    ordinary = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert ordinary.status == "PAUSED"
    assert coordinator.agent_runner.run.await_count == 0

    assert coordinator.register_recovery_authorization(
        project_id="proj-1",
        run_id=ordinary.run_id,
        authorization_reference="legacy-explore-recovery-1",
        actor_identity="operator@example.com",
        source_interface="test",
        issue_number=101,
        provider="antigravity",
        prior_attempt_id=None,
        stage="explore",
    )
    recovered = await coordinator.execute_project_request(
        "proj-1",
        explore_recovery_authorization_id="legacy-explore-recovery-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert recovered.status == "PAUSED"
    assert recovered.current_stage == OrchestrationStage.PROPOSING
    assert coordinator.agent_runner.run.await_count == 1
    run = uow.orchestration_runs.get_by_id(ordinary.run_id)
    assert run is not None
    assert run.stop_details["explore_attempt"]["attempt_id"]
    assert "explore_checkpoint" in run.stop_details


@pytest.mark.asyncio
async def test_complete_files_without_agent_checkpoint_do_not_bypass_propose_authorization(mock_env):
    """A file tree is OpenSpec input, not proof that a previous agent finished."""
    coordinator, uow, _, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    change_dir = repo_dir / "openspec" / "changes" / change_name
    (change_dir / "specs" / "feature").mkdir(parents=True)
    for name in ("proposal.md", "design.md", "tasks.md"):
        (change_dir / name).write_text("# preserved, not yet evidenced")
    (change_dir / "specs" / "feature" / "spec.md").write_text("# old spec")
    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="abc1234",
        current_stage=OrchestrationStage.PROPOSING,
        resumable_stage=OrchestrationStage.PROPOSING,
        stop_details={
            "issue_number": 101,
            "issue_title": "Add caching layer",
            "request_normalization": {"normalized_body": "We need redis caching layer"},
        },
    )
    uow.orchestration_runs.save(run)
    coordinator.agent_runner.run = AsyncMock()
    blocked = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert blocked.status == "PAUSED"
    assert blocked.current_stage == OrchestrationStage.PROPOSING
    assert "authorization" in blocked.message
    coordinator.agent_runner.run.assert_not_awaited()


@pytest.mark.asyncio
async def test_propose_human_question_survives_restart_and_resumes_same_change(mock_env):
    coordinator, uow, _, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="abc1234",
        current_stage=OrchestrationStage.PROPOSING,
        resumable_stage=OrchestrationStage.PROPOSING,
        stop_details={
            "issue_number": 101,
            "issue_title": "Add caching layer",
            "request_normalization": {"normalized_body": "We need redis caching layer"},
        },
    )
    uow.orchestration_runs.save(run)

    human_result = AgentExecutionResult(
        exit_code=0,
        timed_out=False,
        stdout=["diagnostic"],
        stderr=[],
        duration_ms=7,
        final_response=(
            'MINIME_WORKFLOW_RESULT: {"status":"HUMAN_REQUIRED",'
            '"summary":"Architecture decision needed","pending":["¿Redis o memoria local?"]}'
        ),
        final_response_status="COMPLETE",
        workflow_handoff_required=True,
        workflow_handoff=AgentWorkflowHandoff(
            "HUMAN_REQUIRED", "Architecture decision needed", ("¿Redis o memoria local?",)
        ),
    )
    complete_result = AgentExecutionResult(
        exit_code=0,
        timed_out=False,
        stdout=["diagnostic"],
        stderr=[],
        duration_ms=8,
        final_response=(
            'MINIME_WORKFLOW_RESULT: {"status":"COMPLETE",'
            '"summary":"Planning finished","pending":[]}'
        ),
        final_response_status="COMPLETE",
        workflow_handoff_required=True,
        workflow_handoff=AgentWorkflowHandoff("COMPLETE", "Planning finished", ()),
    )

    async def agent_run(**kwargs):
        if "OpenSpec Continue" in kwargs["prompt_context"]:
            assert "Operator clarification for the pending native workflow:" in kwargs["prompt_context"]
            assert "Redis" in kwargs["prompt_context"]
            change_dir = repo_dir / "openspec" / "changes" / change_name
            (change_dir / "specs" / "feature").mkdir(parents=True, exist_ok=True)
            for artifact in ("proposal.md", "design.md", "tasks.md"):
                (change_dir / artifact).write_text("# Preserved OpenSpec content")
            (change_dir / "specs" / "feature" / "spec.md").write_text("# Specification")
            return complete_result
        return human_result

    coordinator.agent_runner.run = AsyncMock(side_effect=agent_run)
    initial = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert initial.status == "HUMAN_REQUIRED"
    assert initial.current_stage == OrchestrationStage.PROPOSING
    assert initial.run_id == run.run_id
    assert initial.human_payload["question"] == "¿Redis o memoria local?"
    persisted = uow.orchestration_runs.get_by_id(run.run_id)
    attempt_id = persisted.stop_details["propose_attempt"]["attempt_id"]
    assert persisted.stop_details["propose_human_required"]["attempt_id"] == attempt_id

    # Re-entry after interruption returns the persisted question without a paid call.
    again = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert again.status == "HUMAN_REQUIRED"
    assert again.human_payload == initial.human_payload
    assert coordinator.agent_runner.run.await_count == 1

    # Clarification alone is not a license for a new model invocation.
    blocked = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Redis",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert blocked.status == "PAUSED"
    assert coordinator.agent_runner.run.await_count == 1

    auth_id = "recover-propose-with-clarification"
    assert coordinator.register_recovery_authorization(
        project_id="proj-1",
        run_id=run.run_id,
        authorization_reference=auth_id,
        actor_identity="operator@example.com",
        source_interface="test",
        issue_number=101,
        provider="antigravity",
        prior_attempt_id=attempt_id,
        stage="propose",
    )
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "PASS", "reason": "complete", "pending": []}
    )
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "FAIL", "stderr": "stop before classification"}
    )
    coordinator.max_correction_attempts = 0
    recovered = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Redis",
        propose_recovery_authorization_id=auth_id,
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )
    assert recovered.run_id == run.run_id
    assert recovered.current_stage == OrchestrationStage.VALIDATING
    assert coordinator.agent_runner.run.await_count == 2
    coordinator.openspec_adapter.planning_status.assert_called_once_with(change_name, repo_dir)
    persisted = uow.orchestration_runs.get_by_id(run.run_id)
    assert "propose_human_required" not in persisted.stop_details


@pytest.mark.asyncio
async def test_agent_reports_incomplete_propose_without_false_completion(mock_env):
    coordinator, _, _, repo_dir = mock_env
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=["Final agent report"],
            stderr=[],
            duration_ms=7,
            final_response=(
                'MINIME_WORKFLOW_RESULT: {"status":"INCOMPLETE",'
                '"summary":"Work remains","pending":["design.md","tasks.md"]}'
            ),
            final_response_status="COMPLETE",
            workflow_handoff_required=True,
            workflow_handoff=AgentWorkflowHandoff(
                "INCOMPLETE", "Work remains", ("design.md", "tasks.md")
            ),
            workflow=MagicMock(operation="propose"),
        )
    )
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "INCOMPLETE", "reason": "canonical artifacts pending", "pending": ["design.md", "tasks.md"]}
    )
    result = await coordinator._run_propose(
        worktree_path=repo_dir,
        provider="antigravity",
        change_name="req-101-add-caching-layer",
        issue_number=101,
        issue_title="Add caching layer",
        issue_body="We need redis caching layer",
        project_id="proj-1",
    )
    assert result["status"] == "INCOMPLETE"
    assert "design.md" in result["message"]
    assert "tasks.md" in result["message"]
    coordinator.agent_runner.run.assert_awaited_once()
    prompt = coordinator.agent_runner.run.await_args.kwargs["prompt_context"]
    assert "every Requirement in every delta spec must contain at least one concrete Scenario" in prompt
    assert "native OpenSpec CLI remains the authority" in prompt


@pytest.mark.asyncio
async def test_agent_claims_complete_but_openspec_still_has_pending_planning(mock_env):
    coordinator, _, _, repo_dir = mock_env
    coordinator.agent_runner.run = AsyncMock(
        return_value=AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=["Report"],
            stderr=[],
            duration_ms=7,
            final_response=(
                'MINIME_WORKFLOW_RESULT: {"status":"COMPLETE",'
                '"summary":"Propose done","pending":[]}'
            ),
            final_response_status="COMPLETE",
            workflow_handoff_required=True,
            workflow_handoff=AgentWorkflowHandoff("COMPLETE", "Propose done", ()),
        )
    )
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "INCOMPLETE", "reason": "still pending", "pending": ["tasks"]}
    )
    result = await coordinator._run_propose(
        worktree_path=repo_dir,
        provider="antigravity",
        change_name="req-101-add-caching-layer",
        issue_number=101,
        issue_title="Add caching layer",
        issue_body="We need redis caching layer",
        project_id="proj-1",
    )
    assert result["status"] == "INCOMPLETE"
    assert "tasks" in result["message"]
    coordinator.openspec_adapter.planning_status.assert_called_once_with(
        "req-101-add-caching-layer", repo_dir
    )
@pytest.mark.asyncio
async def test_validating_unknown_openspec_status_never_redispatches(mock_env):
    coordinator, uow, _, _ = mock_env
    run = OrchestrationRun(
        project_id="proj-1",
        change_name="req-101-add-caching-layer",
        base_sha="abc1234",
        current_stage=OrchestrationStage.VALIDATING,
        resumable_stage=OrchestrationStage.VALIDATING,
        stop_details={
            "issue_number": 101,
            "issue_title": "Add caching layer",
            "request_normalization": {"normalized_body": "Need caching"},
            "propose_attempt": {"attempt_id": "attempt-1", "status": "COMPLETE"},
        },
    )
    uow.orchestration_runs.save(run)
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "UNKNOWN", "reason": "cli unavailable"}
    )
    coordinator._run_propose = AsyncMock(side_effect=AssertionError("redispatch"))

    result = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    assert result.status == "PAUSED"
    assert result.current_stage == OrchestrationStage.VALIDATING
    assert "unobservable" in result.message
    coordinator._run_propose.assert_not_awaited()


@pytest.mark.asyncio
async def test_blocked_feasibility_stops_before_apply_without_spending_attempt(mock_env):
    coordinator, uow, _, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    change_dir = repo_dir / "openspec" / "changes" / change_name
    (change_dir / "specs" / "feature").mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Proposal\nBounded cache behavior.")
    (change_dir / "design.md").write_text("# Design\nUse the existing cache boundary.")
    (change_dir / "tasks.md").write_text("## Verification\n- [ ] 1.1 Validate candidate behavior")
    (change_dir / "specs" / "feature" / "spec.md").write_text(
        "## Requirement: Cache behavior\n### Scenario: Candidate is verifiable\n- WHEN checked\n- THEN evidence is recorded"
    )
    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="abc1234",
        current_stage=OrchestrationStage.VALIDATING,
        resumable_stage=OrchestrationStage.VALIDATING,
        stop_details={
            "issue_number": 101,
            "issue_title": "Add caching layer",
            "request_normalization": {"normalized_body": "We need redis caching layer"},
            "propose_attempt": {"attempt_id": "attempt-1", "status": "COMPLETE"},
        },
    )
    uow.orchestration_runs.save(run)
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "PASS", "pending": []}
    )
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "PASS"}
    )
    coordinator.proposal_feasibility.collect_inputs = MagicMock(
        return_value={
            "status": "READY",
            "candidate_sha": "a" * 40,
            "tasks": [{"task_id": "1.1", "text": "Validate candidate behavior"}],
            "scenarios": [{"scenario_id": "feature:1:1", "text": "Candidate is verifiable"}],
            "capabilities": [],
            "mandatory_blockers": ["Required capability profile:execution is unavailable."],
        }
    )
    coordinator._assess_complexity = AsyncMock(
        return_value=ComplexityAssessment(
            status="VALID",
            evidence="Execution capability is missing.",
            feasibility_status="BLOCKED",
            feasibility_blockers=("Required capability profile:execution is unavailable.",),
            feasibility_actions=("Configure a verified execution profile.",),
        )
    )
    coordinator._run_apply = AsyncMock(side_effect=AssertionError("Apply must not dispatch"))

    result = await coordinator.execute_project_request(
        "proj-1",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    assert result.status == "HUMAN_REQUIRED"
    assert result.current_stage == OrchestrationStage.VALIDATING
    assert result.human_payload["gate"] == "proposal_feasibility"
    assert "execution is unavailable" in result.message
    coordinator._run_apply.assert_not_awaited()
    persisted = uow.orchestration_runs.get_by_id(run.run_id)
    assert persisted is not None
    assert persisted.stop_details["human_payload"]["gate"] == "proposal_feasibility"
    assert not persisted.stop_details.get("apply_attempts")


@pytest.mark.asyncio
async def test_changed_capability_evidence_reassesses_existing_feasibility_gate(mock_env):
    from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety

    coordinator, uow, github, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    change_dir = repo_dir / "openspec" / "changes" / change_name
    (change_dir / "specs" / "feature").mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Proposal\nBounded cache behavior.")
    (change_dir / "design.md").write_text("# Design\nUse the existing cache boundary.")
    (change_dir / "tasks.md").write_text("## Verification\n- [ ] 1.1 Validate candidate behavior")
    (change_dir / "specs" / "feature" / "spec.md").write_text(
        "## Requirement: Cache behavior\n### Scenario: Candidate is verifiable\n- WHEN checked\n- THEN evidence is recorded"
    )
    request_body = "We need redis caching layer"
    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="abc1234",
        current_stage=OrchestrationStage.VALIDATING,
        resumable_stage=OrchestrationStage.VALIDATING,
        stop_details={
            "issue_number": 101,
            "issue_title": "Add caching layer",
            "request_normalization": {
                "normalized_body": request_body,
                "original_body": request_body,
            },
            "propose_attempt": {"attempt_id": "attempt-1", "status": "COMPLETE"},
            "complexity_assessment": {
                "status": "VALID",
                "complexity": None,
                "evidence": "Preview capability was missing.",
                "feasibility_status": "BLOCKED",
                "artifact_hashes": {"proposal.md": "same-artifact"},
                "context_hashes": {
                    "request": "same-request",
                    "capabilities": "old-capability-fingerprint",
                },
            },
            "human_payload": {
                "gate": "proposal_feasibility",
                "question": "Provide verified preview evidence.",
                "options": ["Provide a preview"],
            },
        },
    )
    uow.orchestration_runs.save(run)
    github.get_issue.return_value = ExternalActionResult(
        outcome=ExternalOutcome.SUCCESS,
        source_adapter="github",
        reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
        retry_safety=RetrySafety.SAFE,
        data={"number": 101, "title": "Add caching layer", "body": request_body},
    )
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "PASS", "pending": []}
    )
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "PASS"}
    )
    coordinator._proposal_artifact_hashes = MagicMock(
        return_value={"proposal.md": "same-artifact"}
    )
    coordinator._classification_context_hashes = MagicMock(
        return_value={"request": "same-request"}
    )
    new_inputs = {
        "status": "READY",
        "candidate_sha": "a" * 40,
        "tasks": [{"task_id": "1.1", "text": "Validate candidate behavior"}],
        "scenarios": [{"scenario_id": "feature:1:1", "text": "Candidate is verifiable"}],
        "capabilities": [{"ref": "preview:new-sha", "available": True}],
        "mandatory_blockers": [],
    }
    coordinator.proposal_feasibility.collect_inputs = MagicMock(return_value=new_inputs)
    coordinator._assess_complexity = AsyncMock(
        return_value=ComplexityAssessment(
            status="VALID",
            evidence="The new evidence still does not prove all task preconditions.",
            feasibility_status="BLOCKED",
            feasibility_blockers=("A task precondition remains unverified.",),
            feasibility_actions=("Provide the missing candidate evidence.",),
        )
    )
    coordinator._run_apply = AsyncMock(side_effect=AssertionError("Apply must remain blocked"))

    result = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="The preview is now available.",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    assert result.status == "HUMAN_REQUIRED"
    assert result.current_stage == OrchestrationStage.VALIDATING
    coordinator._assess_complexity.assert_awaited_once()
    assert coordinator._assess_complexity.await_args.kwargs["feasibility_inputs"] == new_inputs
    coordinator._run_apply.assert_not_awaited()


@pytest.mark.asyncio
async def test_changed_authoritative_request_uses_native_update_then_reassesses(mock_env):
    from minime.domain.enums import (
        ExternalOutcome,
        ExternalReasonCode,
        HumanGate,
        OrchestrationStopOutcome,
        RetrySafety,
    )

    coordinator, uow, github, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    change_dir = repo_dir / "openspec" / "changes" / change_name
    (change_dir / "specs" / "feature").mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Proposal\nOld request scope.")
    (change_dir / "design.md").write_text("# Design\nOld request design.")
    (change_dir / "tasks.md").write_text("## Verification\n- [ ] 1.1 Validate candidate behavior")
    (change_dir / "specs" / "feature" / "spec.md").write_text(
        "## Requirement: Cache behavior\n### Scenario: Candidate is verifiable\n- WHEN checked\n- THEN evidence is recorded"
    )
    old_body = "We need redis caching layer"
    new_body = "Add bounded in-memory caching without an external service."
    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="abc1234",
        current_stage=OrchestrationStage.VALIDATING,
        resumable_stage=OrchestrationStage.VALIDATING,
        human_gate=HumanGate.NEEDS_HUMAN,
        stop_outcome=OrchestrationStopOutcome.NEEDS_HUMAN,
        stop_details={
            "issue_number": 101,
            "issue_title": "Add caching layer",
            "request_normalization": {"normalized_body": old_body, "original_body": old_body},
            "propose_attempt": {"attempt_id": "attempt-1", "status": "COMPLETE"},
            "complexity_attempts": [{"attempt_id": "assessment-1", "status": "VALID"}],
            "complexity_assessment": {
                "status": "VALID",
                "complexity": None,
                "evidence": "Old request depended on an unavailable external service.",
                "feasibility_status": "BLOCKED",
                "artifact_hashes": {"proposal.md": "old-artifact"},
                "context_hashes": {"request": old_body, "capabilities": "capability-fingerprint"},
            },
            "human_payload": {
                "gate": "proposal_feasibility",
                "question": "The Request requires an unavailable external service.",
                "options": ["Revise the Request"],
            },
        },
    )
    uow.orchestration_runs.save(run)
    github.get_issue.return_value = ExternalActionResult(
        outcome=ExternalOutcome.SUCCESS,
        source_adapter="github",
        reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
        retry_safety=RetrySafety.SAFE,
        data={
            "number": 101,
            "title": "Use bounded in-memory caching",
            "body": new_body,
        },
    )
    coordinator._run_propose = AsyncMock(
        return_value={"status": "READY_TO_VALIDATE", "message": "Native Update completed."}
    )
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "PASS", "pending": []}
    )
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "PASS"}
    )
    coordinator._proposal_artifact_hashes = MagicMock(return_value={"proposal.md": "new-artifact"})
    coordinator._classification_context_hashes = MagicMock(
        side_effect=lambda _run, _number, title, body: {"request": f"{title}:{body}"}
    )
    updated_inputs = {
        "status": "READY",
        "candidate_sha": "b" * 40,
        "tasks": [{"task_id": "1.1", "text": "Validate candidate behavior"}],
        "scenarios": [{"scenario_id": "feature:1:1", "text": "Candidate is verifiable"}],
        "capabilities": [{"ref": "workflow:execution:apply", "available": True}],
        "mandatory_blockers": [],
    }
    coordinator.proposal_feasibility.collect_inputs = MagicMock(return_value=updated_inputs)
    coordinator._assess_complexity = AsyncMock(
        return_value=ComplexityAssessment(
            status="VALID",
            evidence="The revised Request was assessed against its updated artifacts.",
            feasibility_status="BLOCKED",
            feasibility_blockers=("A revised task still lacks verified completion evidence.",),
            feasibility_actions=("Provide observable evidence for task 1.1.",),
        )
    )
    coordinator._run_apply = AsyncMock(side_effect=AssertionError("Apply must remain blocked"))

    result = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="The Request was revised to use bounded in-memory caching.",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    assert result.status == "HUMAN_REQUIRED"
    assert result.current_stage == OrchestrationStage.VALIDATING
    coordinator._run_propose.assert_awaited_once()
    assert coordinator._run_propose.await_args.kwargs["pending_revision"] is True
    assert coordinator._run_propose.await_args.kwargs["continue_existing"] is True
    coordinator.openspec_adapter.validate_change_strict.assert_called_once_with(change_name, repo_dir)
    coordinator._assess_complexity.assert_awaited_once()
    assert new_body in coordinator._classification_context_hashes.call_args.args[-1]
    coordinator._run_apply.assert_not_awaited()


@pytest.mark.asyncio
async def test_selected_feasibility_update_option_dispatches_native_update(mock_env):
    from minime.domain.enums import (
        ExternalOutcome,
        ExternalReasonCode,
        HumanGate,
        OrchestrationStopOutcome,
        RetrySafety,
    )

    coordinator, uow, github, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    change_dir = repo_dir / "openspec" / "changes" / change_name
    (change_dir / "specs" / "feature").mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Proposal\nBounded cache behavior.")
    (change_dir / "design.md").write_text("# Design\nUse the existing cache boundary.")
    (change_dir / "tasks.md").write_text("## Implementation\n- [ ] 1.1 Add cache")
    (change_dir / "specs" / "feature" / "spec.md").write_text(
        "## Requirement: Cache behavior\n### Scenario: Candidate is verifiable\n- WHEN checked\n- THEN evidence is recorded"
    )
    request_body = "Add bounded in-memory caching."
    selected_option = "Actualizar la solicitud mediante el flujo nativo OpenSpec Update y validarla de nuevo"
    blockers = ["task 1.1 has unverified precondition evidence required before Apply"]
    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="abc1234",
        current_stage=OrchestrationStage.VALIDATING,
        resumable_stage=OrchestrationStage.VALIDATING,
        human_gate=HumanGate.NEEDS_HUMAN,
        stop_outcome=OrchestrationStopOutcome.NEEDS_HUMAN,
        stop_details={
            "issue_number": 101,
            "issue_title": "Add caching layer",
            "request_normalization": {"normalized_body": request_body, "original_body": request_body},
            "propose_attempt": {"attempt_id": "attempt-1", "status": "COMPLETE"},
            "complexity_attempts": [{"attempt_id": "assessment-1", "status": "VALID"}],
            "complexity_assessment": {
                "status": "VALID",
                "complexity": None,
                "evidence": "The task evidence references were not verifiable.",
                "feasibility_status": "BLOCKED",
                "artifact_hashes": {"proposal.md": "old-artifact"},
                "context_hashes": {"request": "same-request", "capabilities": "old-capability"},
                "feasibility_blockers": blockers,
                "task_feasibility": [
                    {
                        "task_id": "1.1",
                        "status": "BLOCKED",
                        "execution_stage": "apply",
                        "preconditions": [
                            {"reference": "openspec validate: change is valid", "status": "UNVERIFIED"}
                        ],
                    }
                ],
                "scenario_coverage": [
                    {"scenario_id": "feature:1:1", "task_ids": ["1.1"]},
                    {"scenario_id": "feature:1:1", "task_ids": ["1.1"]},
                ],
            },
            "human_payload": {
                "gate": "proposal_feasibility",
                "question": "The proposal has unverified preconditions.",
                "options": [selected_option, "Aportar evidencia verificable de la capacidad o precondición que falta"],
                "blockers": blockers,
                "candidate_sha": "a" * 40,
                "task_feasibility": [
                    {
                        "task_id": "1.1",
                        "status": "BLOCKED",
                        "execution_stage": "apply",
                        "preconditions": [
                            {"reference": "openspec validate: change is valid", "status": "UNVERIFIED"}
                        ],
                    }
                ],
                "scenario_coverage": [
                    {"scenario_id": "feature:1:1", "task_ids": ["1.1"]},
                    {"scenario_id": "feature:1:1", "task_ids": ["1.1"]},
                ],
                "artifact_hashes": {"proposal.md": "old-artifact"},
                "context_hashes": {"request": "same-request", "capabilities": "old-capability"},
            },
        },
    )
    uow.orchestration_runs.save(run)
    github.get_issue.return_value = ExternalActionResult(
        outcome=ExternalOutcome.SUCCESS,
        source_adapter="github",
        reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
        retry_safety=RetrySafety.SAFE,
        data={"number": 101, "title": "Add caching layer", "body": request_body},
    )
    coordinator._run_propose = AsyncMock(
        return_value={"status": "READY_TO_VALIDATE", "message": "Native Update completed."}
    )
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "PASS", "pending": []}
    )
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "PASS"}
    )
    coordinator._proposal_artifact_hashes = MagicMock(return_value={"proposal.md": "new-artifact"})
    coordinator._classification_context_hashes = MagicMock(return_value={"request": "same-request"})
    feasibility_inputs = {
        "status": "READY",
        "candidate_sha": "a" * 40,
        "tasks": [{"task_id": "1.1", "text": "Add cache"}],
        "scenarios": [{"scenario_id": "feature:1:1", "text": "Candidate is verifiable"}],
        "capabilities": [],
        "mandatory_blockers": [],
    }
    coordinator.proposal_feasibility.collect_inputs = MagicMock(return_value=feasibility_inputs)
    coordinator._assess_complexity = AsyncMock(
        return_value=ComplexityAssessment(
            status="VALID",
            evidence="The updated proposal still needs a verified precondition.",
            feasibility_status="BLOCKED",
            feasibility_blockers=("task 1.1 remains unverified",),
            feasibility_actions=("Provide verified evidence for task 1.1.",),
        )
    )
    coordinator._run_apply = AsyncMock(side_effect=AssertionError("Apply must remain blocked"))

    result = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification=selected_option,
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    assert result.status == "HUMAN_REQUIRED"
    assert result.current_stage == OrchestrationStage.VALIDATING
    coordinator._run_propose.assert_awaited_once()
    assert coordinator._run_propose.await_args.kwargs["pending_revision"] is True
    assert coordinator._run_propose.await_args.kwargs["continue_existing"] is True
    assert "native OpenSpec Update" in coordinator._run_propose.await_args.kwargs["operator_clarification"]
    assert blockers[0] in coordinator._run_propose.await_args.kwargs["operator_clarification"]
    assert '"task_id": "1.1"' in coordinator._run_propose.await_args.kwargs["operator_clarification"]
    assert '"scenario_id": "feature:1:1"' in coordinator._run_propose.await_args.kwargs["operator_clarification"]
    assert "old-artifact" in coordinator._run_propose.await_args.kwargs["operator_clarification"]
    assert "duplicate/missing scenario IDs" in coordinator._run_propose.await_args.kwargs["operator_clarification"]
    coordinator.openspec_adapter.validate_change_strict.assert_called_once_with(change_name, repo_dir)
    coordinator._assess_complexity.assert_awaited_once()
    coordinator._run_apply.assert_not_awaited()


def test_feasibility_update_selection_requires_exact_offered_option():
    from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator

    gate = {
        "options": [
            "Actualizar la solicitud mediante el flujo nativo OpenSpec Update y validarla de nuevo",
            "Aportar evidencia verificable de la capacidad o precondición que falta",
        ]
    }
    selected_update = gate["options"][0]
    selected_evidence = gate["options"][1]

    assert NativeOrchestrationCoordinator._selected_feasibility_update_option(
        gate, selected_update
    ) == selected_update
    assert NativeOrchestrationCoordinator._selected_feasibility_update_option(
        gate, selected_evidence
    ) is None
    assert NativeOrchestrationCoordinator._selected_feasibility_update_option(
        gate, "Please do an OpenSpec Update"
    ) is None


@pytest.mark.asyncio
async def test_stored_blocked_feasibility_revalidated_to_executable_without_new_agent_call(mock_env):
    import json

    from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
    coordinator, uow, github, repo_dir = mock_env
    change_name = "req-101-add-caching-layer"
    change_dir = repo_dir / "openspec" / "changes" / change_name
    (change_dir / "specs" / "feature").mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Proposal\nBounded cache behavior.")
    (change_dir / "design.md").write_text("# Design\nUse the existing cache boundary.")
    (change_dir / "tasks.md").write_text("## Verification\n- [ ] 1.1 Validate candidate behavior")
    (change_dir / "specs" / "feature" / "spec.md").write_text(
        "## Requirement: Cache behavior\n### Scenario: Candidate is verifiable\n- WHEN checked\n- THEN evidence is recorded"
    )

    artifact_hashes = coordinator._proposal_artifact_hashes(repo_dir, change_name)
    context_hashes = coordinator._classification_context_hashes(
        MagicMock(run_id="run-1", project_id="proj-1", change_name=change_name, base_sha="abc1234"),
        101,
        "Add caching layer",
        "We need redis caching layer",
    )
    # The stored report from the previous thinking agent invocation
    structured_payload = {
        "complexity": "moderate",
        "evidence": "Valid candidate proposal.",
        "feasibility": {
            "tasks": [
                {
                    "task_id": "1.1",
                    "actor": "execution",
                    "execution_stage": "apply",
                    "capability_evidence_refs": ["profile:execution", "workflow:execution:apply"],
                    "depends_on_task_ids": [],
                    "preconditions": [
                        {
                            "required_before_stage": "apply",
                            "satisfied": True,
                            "evidence_refs": ["operator:confirmed", "workflow:execution:apply"],
                        }
                    ],
                    "completion_evidence": "Candidate behavior verified.",
                }
            ],
            "scenario_coverage": [
                {"scenario_id": "feature:1:1", "task_ids": ["1.1"], "evidence_stage": "apply", "verification_mode": "other"}
            ],
            "blockers": [],
            "resolution_options": [],
        },
    }
    raw_structured = json.dumps(structured_payload)

    run = OrchestrationRun(
        project_id="proj-1",
        change_name=change_name,
        base_sha="abc1234",
        current_stage=OrchestrationStage.VALIDATING,
        resumable_stage=OrchestrationStage.VALIDATING,
        human_gate="NEEDS_HUMAN",
        stop_outcome="NEEDS_HUMAN",
        stop_reason="La propuesta sigue sin aceptarse: hay tareas sin una ruta ejecutable verificada.",
        stop_details={
            "issue_number": 101,
            "issue_title": "Add caching layer",
            "request_normalization": {
                "original_body": "We need redis caching layer",
                "normalized_body": "We need redis caching layer",
            },
            "propose_attempt": {"attempt_id": "attempt-1", "status": "COMPLETE"},
            "complexity_attempts": [{"attempt_id": "assessment-1", "status": "VALID"}],
            "complexity_assessment": {
                "status": "VALID",
                "complexity": "moderate",
                "evidence": "Prior attempt had unverified precondition.",
                "feasibility_status": "BLOCKED",
                "feasibility_blockers": ["task 1.1 has unverified precondition evidence"],
                "feasibility_actions": ["Aportar evidencia verificable"],
                "structured_output": raw_structured,
                "artifact_hashes": artifact_hashes,
                "context_hashes": context_hashes,
            },
            "human_payload": {
                "gate": "proposal_feasibility",
                "question": "La propuesta sigue sin aceptarse: hay tareas sin una ruta ejecutable verificada.",
                "options": ["Aportar evidencia verificable"],
            },
        },
    )
    uow.orchestration_runs.save(run)

    github.get_issue.return_value = ExternalActionResult(
        outcome=ExternalOutcome.SUCCESS,
        source_adapter="github",
        reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
        retry_safety=RetrySafety.SAFE,
        data={"number": 101, "title": "Add caching layer", "body": "We need redis caching layer"},
    )
    coordinator.openspec_adapter.planning_status = MagicMock(
        return_value={"status": "PASS", "pending": []}
    )
    coordinator.openspec_adapter.validate_change_strict = MagicMock(
        return_value={"status": "PASS"}
    )
    coordinator._assess_complexity = AsyncMock(
        side_effect=AssertionError("Must NOT call thinking agent when stored assessment revalidates!")
    )
    coordinator._run_apply = AsyncMock(
        return_value=MagicMock(success=True, tests_passed=True, test_evidence="ok")
    )

    feasibility_inputs = {
        "status": "READY",
        "candidate_sha": "a" * 40,
        "change_name": change_name,
        "openspec_path": "openspec",
        "tasks": [{"task_id": "1.1", "text": "Validate candidate behavior"}],
        "scenarios": [{"scenario_id": "feature:1:1", "text": "Candidate is verifiable"}],
        "capabilities": [
            {"ref": "profile:execution", "kind": "configured_profile", "available": True},
            {"ref": "workflow:execution:apply", "kind": "executable_workflow", "available": True},
            {"ref": "operator:confirmed", "kind": "operator_authorization", "available": True},
        ],
        "mandatory_blockers": [],
    }
    coordinator.proposal_feasibility.collect_inputs = MagicMock(return_value=feasibility_inputs)

    result = await coordinator.execute_project_request(
        "proj-1",
        operator_clarification="Re-evaluate feasibility.",
        thinker_provider="antigravity",
        implementer_provider="antigravity",
        reviewer_provider="antigravity",
    )

    coordinator._assess_complexity.assert_not_awaited()
    assert coordinator._run_apply.await_count >= 1
    assert result.current_stage != OrchestrationStage.VALIDATING
    persisted = uow.orchestration_runs.get_by_id(run.run_id)
    assert persisted is not None
    assert persisted.stop_details.get("complexity") == "moderate"
    assert persisted.stop_details["complexity_assessment"]["feasibility_status"] == "EXECUTABLE"
