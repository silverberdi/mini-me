from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.adapters.github import GitHubAdapter, PullRequestLookupState
from minime.domain.enums import HumanGate, OperatorActionStatus, OrchestrationStage
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.watchdog_service import WatchdogObservationService


def _make_run(
    *,
    stage: OrchestrationStage = OrchestrationStage.IMPLEMENTING,
    stop_details: dict | None = None,
    human_gate: HumanGate | None = None,
):
    return SimpleNamespace(
        run_id="run-696",
        project_id="multiplo",
        change_name="req-144-test",
        current_stage=stage,
        current_generation=1,
        current_candidate_sha="abc1234567890",
        base_sha="oldbase1111111",
        branch_name="openspec/request-144-test",
        active_job_id="job-696",
        is_active=True,
        human_gate=human_gate,
        stop_outcome=None,
        stop_details=dict(stop_details or {}),
    )


def _make_uow(run):
    saved_events = []
    saved_actions = []
    saved_diagnoses = []
    job = SimpleNamespace(job_id="job-696", base_sha="oldbase1111111")
    ownership = SimpleNamespace(project_id="multiplo", run_id=run.run_id, source_base_sha="oldbase1111111")

    uow = SimpleNamespace(
        orchestration_runs=SimpleNamespace(save=MagicMock()),
        jobs=SimpleNamespace(get_by_id=MagicMock(return_value=job), save=MagicMock()),
        worktree_ownership=SimpleNamespace(list_by_run=MagicMock(return_value=[ownership]), save=MagicMock()),
        operator_actions=SimpleNamespace(
            list_by_run=MagicMock(return_value=saved_actions),
            save=MagicMock(side_effect=lambda act: saved_actions.append(act)),
        ),
        orchestration_stage_events=SimpleNamespace(
            list_by_run=MagicMock(return_value=saved_events),
            save=MagicMock(side_effect=lambda ev: saved_events.append(ev)),
            get_by_transition_key=MagicMock(return_value=None),
        ),
        watchdog=SimpleNamespace(save_diagnosis=MagicMock(side_effect=lambda d: saved_diagnoses.append(d))),
        claims=SimpleNamespace(release_claims_for_run=MagicMock()),
        commit=MagicMock(),
        _job=job,
        _ownership=ownership,
        _events=saved_events,
        _actions=saved_actions,
        _diagnoses=saved_diagnoses,
    )
    return uow


def test_parse_semantic_diagnosis_accepts_playbooks_d_e_f_and_structural_none():
    parsed_d = WatchdogObservationService._parse_semantic_diagnosis(
        '{"classification":"runtime_remediation","playbook":"d","what_is_happening":"x"}'
    )
    assert parsed_d is not None
    assert parsed_d["playbook"] == "D"

    parsed_struct = WatchdogObservationService._parse_semantic_diagnosis(
        '{"classification":"structural_improvement_required","playbook":"none","what_is_happening":"loop"}'
    )
    assert parsed_struct is not None
    assert parsed_struct["classification"] == "structural_improvement_required"
    assert parsed_struct["playbook"] == "none"


def test_observe_stalled_run_includes_bounded_run_context_and_propagates_playbook(monkeypatch):
    monkeypatch.setattr("minime.services.watchdog_service.process_identity_state", lambda _id: "GONE")
    svc = WatchdogObservationService()
    run = _make_run(
        stop_details={
            "pending_corrections": [{"location": "js/app.js", "severity": "MAJOR"}],
            "pr1_merge_commit_sha": "merged999999",
            "partial_implementation_recovery": {"attempt_id": "att-1"},
        }
    )
    now = datetime.now(UTC)
    old_event = SimpleNamespace(
        event_type="STAGE_INVOCATION_STARTED",
        from_stage=OrchestrationStage.IMPLEMENTING,
        created_at=now - timedelta(minutes=25),
        evidence_references={
            "attempt_id": "att-1",
            "candidate": {"candidate_sha": "abc1234567890", "generation": 1},
        },
    )
    proc_event = SimpleNamespace(
        event_type="STAGE_INVOCATION_PROCESS_STARTED",
        from_stage=OrchestrationStage.IMPLEMENTING,
        created_at=now - timedelta(minutes=25),
        evidence_references={"attempt_id": "att-1", "process_identity": {"pid": 999999}},
    )
    obs = svc.observe(
        run,
        [old_event, proc_event],
        threshold_minutes=15,
        force=True,
        now=now,
    )
    assert obs is not None
    assert "run_context" in obs["evidence"]
    assert obs["evidence"]["run_context"]["pr1_merge_commit_sha"] == "merged999999"

    obs["evidence"]["semantic_structured"] = {
        "classification": "runtime_remediation",
        "playbook": "E",
        "recommended_action": "Clear orphaned partial_implementation_recovery",
    }
    uow = _make_uow(run)
    action, err = svc.create_mechanical_recovery_action(
        uow,
        run,
        obs,
        actor_identity="watchdog:auto",
    )
    assert err is None
    assert action is not None
    assert action.parameters_json["playbook"] == "E"
    assert "Clear orphaned" in action.parameters_json["remediation_context"]


@pytest.mark.asyncio
async def test_execute_watchdog_playbook_d_e_f(tmp_path: Path):
    wt_manager = SimpleNamespace(remove_clean_worktree_path=AsyncMock())
    coord = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=MagicMock(),
        worktree_manager=wt_manager,
        agent_runner=MagicMock(),
    )

    # Playbook D: reanchor_post_pr1_worktree
    run_d = _make_run(stop_details={"pr1_merge_commit_sha": "newbase9999999"})
    uow_d = _make_uow(run_d)
    act_d = SimpleNamespace(
        action_request_id="act-d",
        parameters_json={"playbook": "D"},
        status=OperatorActionStatus.ACCEPTED,
        result_payload_json={},
    )
    res_d = await coord.execute_watchdog_playbook(uow_d, run_d, act_d, worktree_path=tmp_path)
    assert res_d["status"] == "RESOLVED"
    assert res_d["reanchored_base_sha"] == "newbase9999999"
    assert run_d.base_sha == "newbase9999999"
    assert uow_d._job.base_sha == "newbase9999999"
    assert uow_d._ownership.source_base_sha == "newbase9999999"
    assert act_d.status == OperatorActionStatus.COMPLETED
    assert any(ev.event_type == "SRE_UNBLOCKER_RESOLVED" for ev in uow_d._events)

    # Playbook E: clear_orphaned_recovery_claim
    run_e = _make_run(
        human_gate=HumanGate.NEEDS_HUMAN,
        stop_details={
            "partial_implementation_recovery": {"attempt_id": "att-1"},
            "recovery_hold": {"stage": "apply"},
        },
    )
    uow_e = _make_uow(run_e)
    act_e = SimpleNamespace(
        action_request_id="act-e",
        parameters_json={"playbook": "E"},
        status=OperatorActionStatus.ACCEPTED,
        result_payload_json={},
    )
    res_e = await coord.execute_watchdog_playbook(uow_e, run_e, act_e)
    assert res_e["status"] == "RESOLVED"
    assert "partial_implementation_recovery" not in run_e.stop_details
    assert "recovery_hold" not in run_e.stop_details
    assert run_e.human_gate is None
    uow_e.claims.release_claims_for_run.assert_called_once_with("run-696")

    # Playbook F: resync_doc_close_branch
    run_f = _make_run(
        stage=OrchestrationStage.DOC_CLOSING,
        stop_details={"pr2_number": 99, "pr2_url": "https://example/99", "doc_worktree_path": str(tmp_path)},
    )
    uow_f = _make_uow(run_f)
    act_f = SimpleNamespace(
        action_request_id="act-f",
        parameters_json={"playbook": "F"},
        status=OperatorActionStatus.ACCEPTED,
        result_payload_json={},
    )
    res_f = await coord.execute_watchdog_playbook(uow_f, run_f, act_f, worktree_path=tmp_path)
    assert res_f["status"] == "RESOLVED"
    assert run_f.current_stage == OrchestrationStage.PR1_MERGED
    assert "pr2_number" not in run_f.stop_details


def test_github_pr_lookup_prefers_open_over_merged():
    adapter = GitHubAdapter(token="test-token")
    calls = []

    def fake_request(method, path, params=None, **_kwargs):
        calls.append(params["state"])
        if params["state"] == "open":
            return SimpleNamespace(
                status_code=200,
                json=lambda: [
                    {
                        "number": 189,
                        "html_url": "https://github.com/org/repo/pull/189",
                        "state": "open",
                        "title": "Fix E2E",
                        "body": "Corrective PR",
                        "head": {"sha": "head123", "ref": "openspec/req-144"},
                        "base": {"ref": "main"},
                    }
                ],
            )
        raise AssertionError("Should not query state=all when open PR is found")

    adapter._request = fake_request
    lookup = adapter._get_pull_request_lookup("org/repo", "openspec/req-144", "main")
    assert lookup.state == PullRequestLookupState.FOUND_EXACT
    assert lookup.pull_request["number"] == 189
    assert calls == ["open"]


def test_structural_improvement_required_does_not_create_retry():
    svc = WatchdogObservationService()
    run = _make_run(human_gate=HumanGate.NEEDS_HUMAN)
    obs = {
        "id": "obs-struct",
        "stage": "IMPLEMENTING",
        "root_cause": "repeated_pending_corrections",
        "evidence": {
            "semantic_structured": {
                "classification": "structural_improvement_required",
                "playbook": "none",
            }
        },
    }
    uow = _make_uow(run)
    action, err = svc.create_mechanical_recovery_action(
        uow,
        run,
        obs,
        actor_identity="watchdog:auto",
    )
    assert action is None
    assert err is not None
    assert run.human_gate == HumanGate.NEEDS_HUMAN
