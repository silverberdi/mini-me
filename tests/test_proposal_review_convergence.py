"""Tests for proposal review convergence context (preventing reviewer ping-pong)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.domain.enums import FindingSeverity, OrchestrationStage
from minime.domain.models import OrchestrationRun
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


def test_format_proposal_review_history_empty_when_no_prior_decisions() -> None:
    assert NativeOrchestrationCoordinator._format_proposal_review_history({}) == ""
    assert (
        NativeOrchestrationCoordinator._format_proposal_review_history(
            {"resolved_human_gates": [], "proposal_review": {"findings": []}}
        )
        == ""
    )


def test_format_proposal_review_history_includes_resolved_gates_and_prior_findings() -> None:
    details = {
        "resolved_human_gates": [
            {
                "stage": "PROPOSAL_REVIEW",
                "gate": "proposal_review_escalation",
                "response": "Keep refresh response minimal with token and csrfToken.",
            }
        ]
    }
    prior_review = {
        "findings": [
            {
                "severity": "MAJOR",
                "location": "design.md Decisión 4",
                "violated_requirement": "Double refresh across tabs",
                "expected_correction": "Coordinate via BroadcastChannel",
            }
        ]
    }
    formatted = NativeOrchestrationCoordinator._format_proposal_review_history(
        details, prior_review=prior_review
    )
    assert "Resolved human gate decisions:" in formatted
    assert "[PROPOSAL_REVIEW/proposal_review_escalation]" in formatted
    assert "Keep refresh response minimal with token and csrfToken." in formatted
    assert "Previous review round findings" in formatted
    assert "[MAJOR] design.md Decisión 4: Double refresh across tabs" in formatted
    assert "Coordinate via BroadcastChannel" in formatted


@pytest.mark.asyncio
async def test_run_proposal_review_appends_convergence_context_when_present(
    tmp_path: Path,
) -> None:
    change_dir = tmp_path / "openspec" / "changes" / "req-3-auth"
    change_dir.mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Proposal\n", encoding="utf-8")
    (change_dir / "design.md").write_text("# Design\n", encoding="utf-8")
    (change_dir / "tasks.md").write_text("# Tasks\n", encoding="utf-8")

    captured_prompts: list[str] = []

    class CapturingRunner:
        async def run(self, **kwargs):
            captured_prompts.append(kwargs["prompt_context"])
            return SimpleNamespace(
                exit_code=0,
                stdout="",
                stderr="",
                response_output='{"verdict":"READY_TO_MERGE","summary":"ok","findings":[]}',
            )

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: None,
        github_adapter=SimpleNamespace(),
        worktree_manager=SimpleNamespace(),
        agent_runner=CapturingRunner(),
    )

    res = await coordinator._run_proposal_review(
        tmp_path,
        "opencode",
        "req-3-auth",
        prior_review_context="- [PROPOSAL_REVIEW] Use BroadcastChannel for refresh lock",
    )
    assert res["status"] == "approved"
    assert len(captured_prompts) == 1
    assert "Convergence Context" in captured_prompts[0]
    assert "Use BroadcastChannel for refresh lock" in captured_prompts[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("pending_revision", [False, True])
async def test_native_propose_and_update_receive_paths_without_spec_content(
    tmp_path: Path, pending_revision: bool
) -> None:
    change_dir = tmp_path / "openspec" / "changes" / "issue-cache"
    delta_specs = change_dir / "specs" / "cache-contract"
    delta_specs.mkdir(parents=True)
    for filename in ("proposal.md", "design.md", "tasks.md"):
        (change_dir / filename).write_text("Redis cache retention\n", encoding="utf-8")
    (delta_specs / "spec.md").write_text("Redis cache retention contract\n", encoding="utf-8")
    main_spec = tmp_path / "openspec" / "specs" / "cache-contract" / "spec.md"
    main_spec.parent.mkdir(parents=True)
    main_spec.write_text("Redis cache retention is 300 seconds.\n", encoding="utf-8")

    class CapturingRunner:
        def __init__(self) -> None:
            self.prompt = ""

        def resolve_workflow(self, **kwargs):
            return SimpleNamespace(dispatch_command="native update" if pending_revision else "native propose")

        async def run(self, **kwargs):
            self.prompt = kwargs["prompt_context"]
            return SimpleNamespace(
                exit_code=0,
                response_output="planning ready",
                final_response_status="COMPLETE",
            )

    runner = CapturingRunner()
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: None,
        github_adapter=SimpleNamespace(),
        worktree_manager=SimpleNamespace(),
        agent_runner=runner,
        openspec_adapter=SimpleNamespace(
            planning_status=lambda *_: {"status": "PASS", "pending": []}
        ),
    )

    result = await coordinator._run_propose(
        worktree_path=tmp_path,
        provider="codex",
        change_name="issue-cache",
        issue_number=663,
        issue_title="Redis cache retention",
        issue_body="Respect the existing Redis cache contract.",
        pending_revision=pending_revision,
        operator_clarification="Revise the proposal." if pending_revision else None,
    )

    assert result["status"] == "READY_TO_VALIDATE"
    assert "openspec/specs/cache-contract/spec.md" in runner.prompt
    assert "Redis cache retention is 300 seconds." not in runner.prompt


def test_related_openspec_spec_paths_are_ranked_and_capped_at_twenty(tmp_path: Path) -> None:
    specs = tmp_path / "openspec" / "specs"
    for index in range(25):
        spec_dir = specs / f"credential-routing-{index:02d}"
        spec_dir.mkdir(parents=True)
        (spec_dir / "spec.md").write_text(
            "# Credential routing\nProject credential isolation and token routing.\n",
            encoding="utf-8",
        )
    unrelated = specs / "unrelated"
    unrelated.mkdir()
    (unrelated / "spec.md").write_text("Scheduler telemetry and capacity.\n", encoding="utf-8")

    paths = NativeOrchestrationCoordinator._related_openspec_spec_paths(
        tmp_path,
        "issue-credential-routing",
        "Project credential isolation and token routing",
    )

    assert len(paths) == 20
    assert paths == sorted(paths)
    assert all("credential-routing-" in path for path in paths)
    assert "Project credential isolation" not in "\n".join(paths)


def test_related_openspec_spec_paths_returns_empty_when_no_terms_match(tmp_path: Path) -> None:
    spec = tmp_path / "openspec" / "specs" / "scheduler-capacity" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("Scheduler telemetry and queue capacity.\n", encoding="utf-8")

    assert NativeOrchestrationCoordinator._related_openspec_spec_paths(
        tmp_path, "issue-token-routing", "token routing credential isolation"
    ) == []


@pytest.mark.asyncio
async def test_minor_only_proposal_review_clears_stale_revision_before_advancing(
    tmp_path: Path,
) -> None:
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: None,
        github_adapter=SimpleNamespace(),
        worktree_manager=SimpleNamespace(),
        agent_runner=SimpleNamespace(),
    )
    run = OrchestrationRun(
        project_id="mini-me",
        change_name="issue-663",
        base_sha="base-sha",
        current_stage=OrchestrationStage.PROPOSAL_REVIEW,
        stop_details={"pending_proposal_revision": {"findings": ["stale"]}},
    )
    uow = SimpleNamespace(orchestration_runs=MagicMock(), commit=MagicMock())

    result = await coordinator._route_proposal_changes_required(
        uow=uow,
        project_id="mini-me",
        run=run,
        result={"status": "changes_required", "findings": [{"severity": "MINOR"}]},
        worktree_path=tmp_path,
        thinker_provider="codex",
        change_name="issue-663",
    )

    assert result.current_stage == OrchestrationStage.READY_TO_APPLY
    assert run.current_stage == OrchestrationStage.READY_TO_APPLY
    assert "pending_proposal_revision" not in run.stop_details


@pytest.mark.asyncio
async def test_major_proposal_finding_keeps_bounded_correction_and_rereview(
    tmp_path: Path,
) -> None:
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: None,
        github_adapter=SimpleNamespace(),
        worktree_manager=SimpleNamespace(),
        agent_runner=SimpleNamespace(),
    )
    coordinator._review_round = MagicMock(return_value=(0, 3))
    coordinator._run_native_boolean_stage = AsyncMock(return_value=True)
    coordinator._compute_proposal_artifacts_hashes = MagicMock(return_value={"proposal.md": "new"})
    run = OrchestrationRun(
        project_id="mini-me",
        change_name="issue-663",
        base_sha="base-sha",
        current_stage=OrchestrationStage.PROPOSAL_REVIEW,
    )
    uow = SimpleNamespace(orchestration_runs=MagicMock(), commit=MagicMock())

    result = await coordinator._route_proposal_changes_required(
        uow=uow,
        project_id="mini-me",
        run=run,
        result={
            "status": "changes_required",
            "artifact_hashes": {"proposal.md": "old"},
            "findings": [{"severity": FindingSeverity.MAJOR, "expected_correction": "Fix the gap"}],
        },
        worktree_path=tmp_path,
        thinker_provider="codex",
        change_name="issue-663",
    )

    assert result.current_stage == OrchestrationStage.PROPOSAL_REVIEW
    assert "native OpenSpec correction completed" in result.message
    coordinator._run_native_boolean_stage.assert_awaited_once()
    assert run.stop_details["proposal_review"]["round"] == 1
