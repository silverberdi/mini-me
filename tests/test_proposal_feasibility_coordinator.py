from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.domain.enums import HumanGate, OrchestrationStage
from minime.domain.models import OrchestrationRun
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.proposal_feasibility import ProposalFeasibilityEvaluator


@pytest.mark.asyncio
async def test_descriptive_refinement_clears_only_same_candidate_gate_and_records_observation():
    sha = "d" * 40
    saved_text = "1.1 Implement the feature"
    saved_task = {
        "task_id": "1.1",
        "source_text_sha256": ProposalFeasibilityEvaluator.canonical_task_text_sha256("1.1", saved_text),
        "canonical_text_sha256": ProposalFeasibilityEvaluator.canonical_task_text_sha256("1.1", saved_text),
        "actor": "execution",
        "execution_stage": "apply",
        "depends_on_task_ids": [],
        "preconditions": [{"required_before_stage": "verify", "evidence_refs": []}],
    }
    scenario_text = "Scenario: unchanged"
    assessment = {
        "feasibility_status": "EXECUTABLE",
        "task_feasibility": [saved_task],
        "scenario_coverage": [{
            "scenario_id": "spec:1:1",
            "source_text_sha256": __import__("hashlib").sha256(scenario_text.encode()).hexdigest(),
        }],
        "candidate_sha": sha,
    }
    run = OrchestrationRun(
        project_id="project",
        change_name="change",
        base_sha=sha,
        current_stage=OrchestrationStage.IMPLEMENTING,
        human_gate=HumanGate.NEEDS_HUMAN,
        stop_details={
            "complexity_assessment": assessment,
            "human_payload": {
                "gate": "proposal_feasibility",
                "blocked_transition": "verify",
                "candidate_sha": sha,
                "options": ["continue"],
            },
        },
    )
    uow = MagicMock()
    uow.projects.get_by_id.return_value = SimpleNamespace(openspec_path="openspec")
    uow.session = None
    uow.orchestration_runs.get_by_id.return_value = run
    persist_uow = MagicMock()
    persist_uow.orchestration_runs.get_by_id.return_value = run
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(return_value=persist_uow),
        github_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=MagicMock(),
        openspec_adapter=MagicMock(),
    )
    coordinator.proposal_feasibility.collect_inputs = MagicMock(return_value={
        "status": "READY",
        "tasks": [{"task_id": "1.1", "text": "1.1 Implement the feature with clearer detail", "complete": True}],
        "scenarios": [{"scenario_id": "spec:1:1", "text": scenario_text}],
        "capabilities": [],
    })
    coordinator.proposal_feasibility.blockers_before_stage = MagicMock(return_value=("task changed",))
    coordinator._get_git_head_sha = AsyncMock(return_value=sha)
    coordinator._git_run = AsyncMock(return_value=SimpleNamespace(returncode=0, stdout=""))

    result = await coordinator._check_stage_feasibility(
        uow,
        run,
        project_id="project",
        worktree_path=Path("/tmp").resolve(),
        thinker_provider="codex",
        implementer_provider="codex",
        stage="verify",
    )

    assert result is None
    assert run.human_gate is None
    assert "human_payload" not in run.stop_details
    observation = run.stop_details["proposal_feasibility_observations"][0]
    assert observation["candidate_sha"] == sha
    assert observation["classification"] == "DESCRIPTIVE_REFINEMENT"
