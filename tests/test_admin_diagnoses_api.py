from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from minime.api.app import WatchdogDiagnosisRequest, list_watchdog_suggestions, request_run_watchdog_diagnosis
from minime.domain.models import OperatorActionRecord
from minime.services import watchdog_service


def test_admin_diagnoses_returns_pending_persisted_suggestions():
    record = {
        "id": "diagnosis-1",
        "project_id": "project",
        "run_id": "run-1",
        "root_cause": "no_recent_activity",
        "affected_component": "apply",
        "improvement_suggestion": "Review activity signals",
        "suggestion_status": "pending",
        "evidence": {"event_identity": "event-1"},
    }
    uow = SimpleNamespace(
        watchdog=SimpleNamespace(
            list_diagnoses=lambda **kwargs: [record]
            if kwargs["suggestion_status"] == "pending" and kwargs["suggestions_only"]
            else []
        )
    )

    response = list_watchdog_suggestions(object(), uow, status_filter="pending")

    assert response["items"] == [record]
    assert response["items"][0]["suggestion_status"] == "pending"
    assert response["recurrences"] == {"no_recent_activity:apply": 1}


class _DiagnosisRepository:
    def __init__(self):
        self.records = {}

    def get_by_event_identity(self, identity):
        return next((record for record in self.records.values() if record["event_identity"] == identity), None)

    def get_settings(self):
        return {"inactivity_threshold_minutes": 15, "mode": "mechanical_remediation"}

    def save_diagnosis(self, values):
        record = dict(values)
        record.setdefault("id", f"diagnosis-{len(self.records) + 1}")
        self.records[record["id"]] = record
        return record


@pytest.mark.asyncio
async def test_forced_diagnosis_persists_one_watchdog_retry_action(monkeypatch):
    now = datetime.now(UTC) - timedelta(minutes=10)
    run = SimpleNamespace(
        run_id="run-ondemand", project_id="project", change_name="change",
        current_stage="APPLY", current_generation=2, current_candidate_sha="c" * 40,
        is_active=True, human_gate=None, stop_details={}, active_job_id=None,
        updated_at=now,
    )
    events = [SimpleNamespace(
        event_type="STAGE_INVOCATION_STARTED", evidence_references={"candidate": {"stage": "APPLY"}},
        created_at=now, from_stage="APPLY",
    )]
    actions = {}

    class ActionRepository:
        def get_by_request_id(self, request_id):
            return actions.get(request_id)

        def save(self, action):
            actions[action.action_request_id] = action

    watchdog = _DiagnosisRepository()
    uow = SimpleNamespace(
        orchestration_runs=SimpleNamespace(get_by_id=lambda _run_id: run),
        orchestration_stage_events=SimpleNamespace(list_by_run=lambda _run_id: events),
        watchdog=watchdog,
        operator_actions=ActionRepository(),
        commit=lambda: None,
        session=SimpleNamespace(),
    )
    monkeypatch.setattr(watchdog_service, "process_identity_state", lambda _identity: "GONE")
    events[0].evidence_references["attempt_id"] = "attempt-1"
    events.append(SimpleNamespace(
        event_type="STAGE_INVOCATION_PROCESS_STARTED",
        evidence_references={"attempt_id": "attempt-1", "process_identity": {"pid": 9}},
        created_at=now, from_stage="APPLY",
    ))

    first = await request_run_watchdog_diagnosis(
        "project", "run-ondemand", WatchdogDiagnosisRequest(force=True), object(), uow
    )
    second = await request_run_watchdog_diagnosis(
        "project", "run-ondemand", WatchdogDiagnosisRequest(force=True), object(), uow
    )

    assert first["result"] == "recovery_accepted"
    assert first["action"]["actor_identity"] == "system:watchdog_ondemand"
    assert first["action"]["status"] == "ACCEPTED"
    assert second["action"]["action_request_id"] == first["action"]["action_request_id"]
    assert len(actions) == 1
