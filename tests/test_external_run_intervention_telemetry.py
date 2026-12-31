"""Focused contract tests for external Run intervention telemetry."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from minime.domain.enums import OrchestrationStage
from minime.domain.models import OrchestrationRun, OrchestrationStageEvent, Project
from minime.api.app import ExternalRunInterventionPayload, register_external_run_intervention
from minime.services.external_run_intervention_telemetry_service import (
    ExternalInterventionError,
    ExternalRunInterventionTelemetryService,
)
from tests.conftest import InMemoryPersistenceUnitOfWork


NOW = datetime.now(UTC).replace(microsecond=0)


def _uow_with_runs() -> tuple[InMemoryPersistenceUnitOfWork, OrchestrationRun, OrchestrationRun]:
    uow = InMemoryPersistenceUnitOfWork()
    uow.projects.save(Project(project_id="p1", display_name="One", repository="owner/one"))
    uow.projects.save(Project(project_id="p2", display_name="Two", repository="owner/two"))
    runs = []
    for run_id, project_id in (("run-1", "p1"), ("run-2", "p2")):
        run = OrchestrationRun(
            run_id=run_id, project_id=project_id, change_name=f"change-{run_id}",
            base_sha="a" * 40, current_stage=OrchestrationStage.IMPLEMENTING,
            created_at=NOW, updated_at=NOW,
        )
        uow.orchestration_runs.save(run)
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=run_id, from_stage=OrchestrationStage.IMPLEMENTING,
            to_stage=OrchestrationStage.IMPLEMENTING, event_type="STAGE_INVOCATION_STARTED",
            created_at=NOW, evidence_references={"attempt_id": "attempt-1"},
        ))
        runs.append(run)
    return uow, runs[0], runs[1]


def _register(uow, run, **overrides):
    values = {
        "project_id": run.project_id, "run_id": run.run_id,
        "stage": "IMPLEMENTING", "idempotency_id": "external-1",
        "reason": "operator intervention", "action": "repair dependency",
        "evidence": {"result_run_id": run.run_id, "result_stage": "IMPLEMENTING",
                     "result_attempt_id": "attempt-1", "result_status": "SUCCESS",
                     "reference": "artifact://evidence-1"},
        "actor": "operator@example.com", "attempt_id": "attempt-1",
        "declared_agent": "codex",
    }
    values.update(overrides)
    return ExternalRunInterventionTelemetryService(uow).register(**values)


def test_valid_registration_is_append_only_and_sanitized() -> None:
    uow, run, _ = _uow_with_runs()
    before = run.model_copy(deep=True)
    result = _register(uow, run, evidence={
        "result_run_id": run.run_id, "result_stage": "IMPLEMENTING",
        "result_attempt_id": "attempt-1", "result_status": "SUCCESS",
        "reference": "https://example.test/evidence?token=secret-value",
    })
    event = result.event
    assert event.event_type == "EXTERNAL_INTERVENTION_RECORDED"
    assert event.evidence_references["origin"] == "external"
    assert event.evidence_references["classification"] == "confirmed"
    assert "secret-value" not in str(event.evidence_references)
    assert uow.orchestration_runs.get_by_id(run.run_id) == before


def test_registration_uses_server_timestamp_and_discards_client_observed_at(monkeypatch) -> None:
    uow, run, _ = _uow_with_runs()
    server_time = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(
        "minime.services.external_run_intervention_telemetry_service.utc_now",
        lambda: server_time,
    )

    result = register_external_run_intervention(
        project_id=run.project_id,
        run_id=run.run_id,
        payload=ExternalRunInterventionPayload(
            idempotency_id="server-clock-1",
            stage="IMPLEMENTING",
            reason="operator intervention",
            action="repair dependency",
            evidence={},
            observed_at=datetime(1999, 1, 1, tzinfo=UTC),
        ),
        operator=type("Operator", (), {"email": "operator@example.com"})(),
        uow=uow,
    )

    assert result["created_at"] == server_time


@pytest.mark.parametrize(
    ("payload_overrides", "expected_status"),
    [
        ({"stage": "NOT_A_STAGE"}, 422),
        ({"evidence": {"token": "must-not-store"}}, 422),
    ],
)
def test_validation_errors_are_not_idempotency_conflicts(payload_overrides, expected_status) -> None:
    uow, run, _ = _uow_with_runs()
    values = {
        "idempotency_id": "validation-status-1",
        "stage": "IMPLEMENTING",
        "reason": "operator intervention",
        "action": "repair dependency",
        "evidence": {},
    }
    values.update(payload_overrides)

    with pytest.raises(HTTPException) as error:
        register_external_run_intervention(
            project_id=run.project_id,
            run_id=run.run_id,
            payload=ExternalRunInterventionPayload(**values),
            operator=type("Operator", (), {"email": "operator@example.com"})(),
            uow=uow,
        )

    assert error.value.status_code == expected_status


def test_replay_returns_one_event_and_conflicting_identity_is_rejected() -> None:
    uow, run, other = _uow_with_runs()
    first = _register(uow, run)
    replay = _register(uow, run)
    assert replay.replayed is True
    assert replay.event.event_id == first.event.event_id
    assert len(uow.orchestration_stage_events.list_by_run(run.run_id)) == 2
    with pytest.raises(ExternalInterventionError, match="different Run identity"):
        _register(uow, other)
    assert len(uow.orchestration_stage_events.list_by_run(other.run_id)) == 1


@pytest.mark.parametrize("evidence", [
    {},
    {"result_run_id": "other", "result_stage": "IMPLEMENTING", "result_status": "SUCCESS"},
])
def test_insufficient_or_mismatched_result_is_not_confirmed(evidence) -> None:
    uow, run, _ = _uow_with_runs()
    result = _register(uow, run, evidence=evidence)
    assert result.event.evidence_references["classification"] in {"attempt", "ambiguous"}


def test_cross_project_stage_attempt_and_sensitive_evidence_are_rejected() -> None:
    uow, run, other = _uow_with_runs()
    with pytest.raises(ExternalInterventionError, match="belong"):
        _register(uow, run, project_id=other.project_id)
    with pytest.raises(ExternalInterventionError, match="stage"):
        _register(uow, run, stage="VERIFYING")
    with pytest.raises(ExternalInterventionError, match="attempt"):
        _register(uow, run, attempt_id="not-this-attempt")
    with pytest.raises(ExternalInterventionError, match="sensitive"):
        _register(uow, run, evidence={"token": "do-not-store"})


def test_watchdog_origin_is_not_external_rescue() -> None:
    result = ExternalRunInterventionTelemetryService.classify(
        project_id="p1", run_id="run-1", stage="IMPLEMENTING", attempt_id=None,
        action="bounded recovery", evidence={}, origin="watchdog",
    )
    assert result == {"classification": "watchdog_recovery", "result_linked": True}
