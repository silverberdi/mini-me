from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from minime.api.app import get_run_watchdog_records


def _event(event_type, attempt_id=None, *, started_at=None, evidence=None, created_at=None):
    payload = dict(evidence or {})
    if attempt_id is not None:
        payload["attempt_id"] = attempt_id
    if started_at is not None:
        payload["started_at"] = started_at
    return SimpleNamespace(
        event_type=event_type,
        evidence_references=payload,
        created_at=created_at or datetime.now(UTC),
        from_stage="APPLY",
        to_stage="APPLY",
    )


def _uow(run, events):
    return SimpleNamespace(
        orchestration_runs=SimpleNamespace(get_by_id=lambda _run_id: run),
        orchestration_stage_events=SimpleNamespace(list_by_run=lambda _run_id: events),
        job_logs=SimpleNamespace(list_by_job=lambda *_args, **_kwargs: []),
        watchdog=SimpleNamespace(
            get_settings=lambda: {"inactivity_threshold_minutes": 15},
            list_diagnoses=lambda **_kwargs: [],
        ),
    )


def _run(**overrides):
    values = {
        "run_id": "run-1",
        "project_id": "project-1",
        "is_active": True,
        "active_job_id": None,
        "current_stage": "APPLY",
        "stop_details": {},
        "stop_outcome": None,
        "human_gate": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_watchdog_projects_one_unmatched_invocation_with_observed_identity():
    started = datetime.now(UTC) - timedelta(seconds=71)
    run = _run()
    events = [_event("STAGE_INVOCATION_STARTED", "attempt-1", started_at=started,
                     evidence={"execution_role": "execution", "provider_id": "openai", "model_id": "gpt-5"})]

    response = get_run_watchdog_records("project-1", "run-1", object(), _uow(run, events))

    assert response["active_invocation"] == {
        "attempt_id": "attempt-1",
        "stage": "APPLY",
        "execution_role": "execution",
        "provider_id": "openai",
        "model_id": "gpt-5",
        "started_at": started,
    }


@pytest.mark.parametrize("events", [
    [_event("STAGE_INVOCATION_STARTED", "attempt-1"), _event("STAGE_INVOCATION_COMPLETED", "attempt-1")],
    [_event("STAGE_INVOCATION_STARTED", None)],
    [_event("STAGE_INVOCATION_STARTED", "attempt-1"), _event("STAGE_INVOCATION_STARTED", "attempt-2")],
])
def test_watchdog_fails_closed_for_finished_missing_or_ambiguous_invocations(events):
    response = get_run_watchdog_records("project-1", "run-1", object(), _uow(_run(), events))
    assert response["active_invocation"] is None


def test_watchdog_hides_active_invocation_at_human_gate_or_terminal_run():
    start = _event("STAGE_INVOCATION_STARTED", "attempt-1")
    gated = _run(human_gate="NEEDS_HUMAN", stop_outcome="NEEDS_HUMAN",
                 stop_details={"human_payload": {"question": "Choose"}})
    terminal = _run(is_active=False, stop_outcome="COMPLETED")

    assert get_run_watchdog_records("project-1", "run-1", object(), _uow(gated, [start]))["active_invocation"] is None
    assert get_run_watchdog_records("project-1", "run-1", object(), _uow(terminal, [start]))["active_invocation"] is None


def test_watchdog_keeps_latest_worktree_recovery_as_separate_history():
    older = datetime.now(UTC) - timedelta(minutes=2)
    newer = datetime.now(UTC) - timedelta(minutes=1)
    events = [
        _event("WORKTREE_LOCK_RECOVERED", evidence={"recovered": True}, created_at=older),
        _event("WATCHDOG_WORKTREE_REMEDIATED", evidence={"remediated": True}, created_at=newer),
        _event("STAGE_INVOCATION_STARTED", "attempt-1"),
    ]

    response = get_run_watchdog_records("project-1", "run-1", object(), _uow(_run(), events))

    assert response["latest_worktree_recovery"] == {
        "event_type": "WATCHDOG_WORKTREE_REMEDIATED",
        "observed_at": newer,
        "evidence": {"remediated": True},
    }


def test_watchdog_rejects_run_from_another_project():
    with pytest.raises(Exception) as exc:
        get_run_watchdog_records("other-project", "run-1", object(), _uow(_run(), []))
    assert getattr(exc.value, "status_code", None) == 404
