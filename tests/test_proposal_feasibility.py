from __future__ import annotations

import hashlib

from minime.services.proposal_feasibility import ProposalFeasibilityEvaluator


def _scenario(text: str) -> dict[str, str]:
    return {
        "scenario_id": "spec:1:1",
        "text": text,
    }


def _saved_scenario(text: str) -> dict[str, str]:
    return {
        "scenario_id": "spec:1:1",
        "source_text_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def _saved_task(text: str = "1.1 Implement the feature") -> dict[str, object]:
    return {
        "task_id": "1.1",
        "source_text_sha256": ProposalFeasibilityEvaluator.canonical_task_text_sha256("1.1", text),
        "canonical_text_sha256": ProposalFeasibilityEvaluator.canonical_task_text_sha256("1.1", text),
        "actor": "execution",
        "execution_stage": "apply",
        "depends_on_task_ids": [],
        "preconditions": [],
    }


def test_completed_task_description_refinement_is_eligible_and_keeps_hashes():
    saved = _saved_task()
    current = [{"task_id": "1.1", "text": "1.1 Implement the feature with clearer detail", "complete": True}]

    result = ProposalFeasibilityEvaluator.classify_task_discrepancy(
        stage="verify",
        candidate_sha="a" * 40,
        saved_tasks=[saved],
        current_tasks=current,
        saved_scenarios=[_saved_scenario("Scenario: unchanged")],
        current_scenarios=[_scenario("Scenario: unchanged")],
        active_options=["continue"],
    )

    assert result["classification"] == "DESCRIPTIVE_REFINEMENT"
    assert result["eligible"] is True
    assert result["affected_items"][0]["id"] == "1.1"
    assert result["affected_items"][0]["before_sha256"] != result["affected_items"][0]["after_sha256"]
    assert "autorización" not in result["reason"].lower()


def test_changed_scenario_remains_substantive():
    saved = _saved_task()
    result = ProposalFeasibilityEvaluator.classify_task_discrepancy(
        stage="verify",
        candidate_sha="b" * 40,
        saved_tasks=[saved],
        current_tasks=[{"task_id": "1.1", "text": "1.1 Implement the feature", "complete": True}],
        saved_scenarios=[_saved_scenario("Scenario: old")],
        current_scenarios=[_scenario("Scenario: changed")],
        active_options=["continue"],
    )

    assert result["classification"] == "SUBSTANTIVE_DIVERGENCE"
    assert result["eligible"] is False
    assert result["affected_items"] == ["spec:1:1"]


def test_pending_task_and_non_affirmative_option_fail_closed():
    saved = _saved_task()
    result = ProposalFeasibilityEvaluator.classify_task_discrepancy(
        stage="verify",
        candidate_sha="c" * 40,
        saved_tasks=[saved],
        current_tasks=[{"task_id": "1.1", "text": "1.1 Implement changed", "complete": False}],
        saved_scenarios=[_saved_scenario("Scenario: unchanged")],
        current_scenarios=[_scenario("Scenario: unchanged")],
        active_options=["Actualizar la solicitud"],
    )

    assert result["classification"] == "SUBSTANTIVE_DIVERGENCE"
    assert result["eligible"] is False
    assert "pendiente" in result["reason"]
