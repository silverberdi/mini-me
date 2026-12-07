"""Tests for proposal review convergence context (preventing reviewer ping-pong)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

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


def test_clear_current_human_gate_records_response_for_proposal_review_convergence() -> None:
    from minime.domain.models import HumanGate, OrchestrationStage, OrchestrationStopOutcome

    saved: list[object] = []

    class DummyRun:
        run_id = "run-1"
        current_stage = OrchestrationStage.PROPOSAL_REVIEW
        human_gate = HumanGate.NEEDS_HUMAN
        stop_outcome = OrchestrationStopOutcome.NEEDS_HUMAN
        stop_reason = "escalated"
        stop_details = {
            "human_payload": {
                "gate_id": "gate-1",
                "gate": "proposal_review_escalation",
                "question": "Fix findings?",
            }
        }

    uow = SimpleNamespace(
        orchestration_runs=SimpleNamespace(save=lambda r: saved.append(r)),
        commit=lambda: None,
    )
    run = DummyRun()
    NativeOrchestrationCoordinator._clear_current_human_gate(
        uow,
        run,
        response_text="Apply all review corrections",
    )
    resolved = run.stop_details["resolved_human_gates"]
    assert len(resolved) == 1
    assert resolved[0]["response"] == "Apply all review corrections"
    history = NativeOrchestrationCoordinator._format_proposal_review_history(run.stop_details)
    assert "Apply all review corrections" in history
