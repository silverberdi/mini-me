"""Focused contract tests for the Dashboard temporal telemetry projection."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError
from tests.conftest import InMemoryPersistenceUnitOfWork

from minime.domain.enums import OrchestrationStage
from minime.domain.models import (
    BudgetLedgerEntry,
    OrchestrationRun,
    OrchestrationStageEvent,
    Project,
    ProviderEfficiencyMetrics,
)
from minime.services.temporal_multiseries_telemetry_service import (
    TemporalMultiseriesTelemetryService,
    TemporalTelemetryPointDTO,
)
from minime.services.external_run_intervention_telemetry_service import (
    ExternalRunInterventionTelemetryService,
)

NOW = datetime.now(UTC).replace(microsecond=0)


def _run(run_id: str, project_id: str, days_ago: int = 1) -> OrchestrationRun:
    when = NOW - timedelta(days=days_ago)
    return OrchestrationRun(
        run_id=run_id,
        project_id=project_id,
        change_name=f"change-{run_id}",
        base_sha="a" * 40,
        created_at=when,
        updated_at=when,
        current_stage=OrchestrationStage.COMPLETED,
        is_active=False,
    )


def _service() -> tuple[InMemoryPersistenceUnitOfWork, TemporalMultiseriesTelemetryService]:
    uow = InMemoryPersistenceUnitOfWork()
    uow.projects.save(Project(project_id="p1", display_name="Uno", repository="owner/p1"))
    uow.projects.save(Project(project_id="p2", display_name="Dos", repository="owner/p2"))
    return uow, TemporalMultiseriesTelemetryService(uow)


def _completed_stage(uow, run: OrchestrationRun, stage: OrchestrationStage = OrchestrationStage.IMPLEMENTING) -> None:
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=stage, to_stage=stage,
        event_type="STAGE_INVOCATION_COMPLETED", created_at=run.updated_at,
        evidence_references={"attempt_id": f"attempt-{run.run_id}", "status": "COMPLETE"},
    ))


def test_point_rejects_missing_timestamp_or_verifiable_source() -> None:
    with pytest.raises(ValidationError):
        TemporalTelemetryPointDTO(timestamp="", value=1, source_timestamps=[])


def test_autonomy_is_completed_run_share_and_retries_do_not_change_it() -> None:
    uow, service = _service()
    clean = _run("clean", "p1", 2)
    retry = _run("retry", "p2", 1)
    clean.stop_details = {"resolved_human_gates": []}
    retry.stop_details = {"resolved_human_gates": []}
    uow.orchestration_runs.save(clean)
    uow.orchestration_runs.save(retry)
    for run in (clean, retry):
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=run.run_id,
            from_stage=OrchestrationStage.IMPLEMENTING,
            to_stage=OrchestrationStage.COMPLETED,
            created_at=run.created_at,
            event_type="RUN_COMPLETED",
        ))
    uow.provider_efficiency.save(ProviderEfficiencyMetrics(
        run_id="clean", project_id="p1", change_name=clean.change_name,
        productive_attempt_count=4,
    ))
    uow.provider_efficiency.save(ProviderEfficiencyMetrics(
        run_id="retry", project_id="p2", change_name=retry.change_name,
        productive_attempt_count=4, no_progress_attempt_count=2,
        same_sha_retry_count=1, corrective_retry_count=1,
    ))

    projection = service.project("autonomy")
    assert projection.no_data is True
    assert projection.series[0].label == "Global (Todos los proyectos)"


def test_autonomy_window_uses_completion_time_for_long_running_runs() -> None:
    uow, service = _service()
    run = _run("long-running", "p1", 60)
    run.updated_at = NOW - timedelta(days=1)
    run.stop_details = {"resolved_human_gates": []}
    uow.orchestration_runs.save(run)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.COMPLETED,
        created_at=run.updated_at,
        event_type="RUN_COMPLETED",
    ))
    _completed_stage(uow, run)

    projection = service.project("autonomy", window_days=30)

    assert projection.no_data is False
    assert projection.series[1].points[-1].value == 100.0


def test_time_does_not_mix_legacy_duration_sources() -> None:
    uow, service = _service()
    run = _run("timed", "p1", 1)
    uow.orchestration_runs.save(run)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, to_stage=OrchestrationStage.IMPLEMENTING,
        from_stage=OrchestrationStage.IMPLEMENTING,
        created_at=run.created_at,
        evidence_references={"active_machine_duration_ms": 120000},
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, to_stage=OrchestrationStage.PROPOSING,
        from_stage=OrchestrationStage.PROPOSING,
        created_at=run.created_at,
        evidence_references={"stage_duration_ms": 3600000, "interval_type": "human_gate_wait"},
    ))

    projection = service.project("time")
    assert projection.no_data is True
    assert projection.axis == sorted(projection.axis)


def test_cost_requires_liquidated_settlement_and_ignores_tokens() -> None:
    uow, service = _service()
    run = _run("costed", "p1", 1)
    uow.orchestration_runs.save(run)
    uow.budget_ledger.save(BudgetLedgerEntry(
        project_id="p1", job_id="job", change_id=run.change_name,
        provider="openrouter", billing_origin="openrouter", role="execution",
        canonical_model_identity="openrouter/model", amount_usd=Decimal("4.25"),
        total_tokens=999999, entry_type="SETTLEMENT", reservation_id="res",
        created_at=run.created_at,
    ))
    projection = service.project("cost")
    assert projection.series[1].points[0].value == 4.25

    uow.budget_ledger = type(uow.budget_ledger)()
    projection = service.project("cost")
    assert projection.no_data is True


def test_time_requires_verified_run_completion_and_explicit_invocation_interval() -> None:
    uow, service = _service()
    run = _run("timed-duration", "p1", 1)
    uow.orchestration_runs.save(run)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, to_stage=OrchestrationStage.IMPLEMENTING,
        from_stage=OrchestrationStage.IMPLEMENTING,
        created_at=run.created_at,
        event_type="STAGE_INVOCATION_STARTED",
        evidence_references={"attempt_id": "attempt-1", "started_at": run.created_at.isoformat()},
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, to_stage=OrchestrationStage.IMPLEMENTING,
        from_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_COMPLETED", created_at=run.updated_at,
        evidence_references={"attempt_id": "attempt-1", "status": "COMPLETE", "duration_ms": 180000},
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, to_stage=OrchestrationStage.COMPLETED,
        from_stage=OrchestrationStage.COMPLETED, event_type="RUN_COMPLETED", created_at=run.updated_at,
    ))
    projection = service.project("time")
    effective = next(series for series in projection.series if series.measure_id == "effective_work" and series.project_id == "p1")
    elapsed = next(series for series in projection.series if series.measure_id == "total_elapsed" and series.project_id == "p1")
    wait = next(series for series in projection.series if series.measure_id == "observed_wait" and series.project_id == "p1")
    assert effective.points[0].value == 3.0
    assert elapsed.points[0].value >= 0
    assert wait.points[0].value == 0
    assert effective.points[0].quality == "partial"
    assert effective.points[0].source_coverage == "internal_run_linked_only"
    assert projection.comparable_since == run.updated_at.isoformat()


def test_autonomy_derived_from_stage_events_when_metrics_absent() -> None:
    uow, service = _service()
    run = _run("event-autonomy", "p1", 1)
    run.stop_details = {"resolved_human_gates": []}
    uow.orchestration_runs.save(run)
    # Retries and failed stage attempts are not operator-intervention counts.
    for _ in range(3):
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            event_type="STAGE_INVOCATION_COMPLETED",
            run_id=run.run_id, to_stage=OrchestrationStage.IMPLEMENTING,
            from_stage=OrchestrationStage.IMPLEMENTING,
            created_at=run.created_at,
            evidence_references={"status": "COMPLETE", "recovery_count": 0},
        ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        event_type="STAGE_INVOCATION_COMPLETED",
        run_id=run.run_id, to_stage=OrchestrationStage.PROPOSING,
        from_stage=OrchestrationStage.PROPOSING,
        created_at=run.created_at,
        evidence_references={"status": "FAILED", "recovery_count": 0},
    ))
    projection = service.project("autonomy")
    point = projection.series[1].points[0]
    assert point.value == 50.0
    assert point.autonomy_outcomes == {"no_intervention": 1, "technical_block": 1}
    assert point.eligible_stage_count == 2


def test_autonomy_penalizes_failed_abandoned_and_human_required_events() -> None:
    uow, service = _service()
    run = _run("event-penalties", "p1", 1)
    run.stop_details = {"resolved_human_gates": [{"gate_id": "gate-1", "response": "continue", "type": "technical"}]}
    uow.orchestration_runs.save(run)
    # 4 completed stages
    for _ in range(4):
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            event_type="STAGE_INVOCATION_COMPLETED",
            run_id=run.run_id, to_stage=OrchestrationStage.IMPLEMENTING,
            from_stage=OrchestrationStage.IMPLEMENTING,
            created_at=run.created_at,
            evidence_references={"status": "COMPLETE", "recovery_count": 0},
        ))
    # 1 failed, 1 abandoned, 1 human required
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        event_type="STAGE_INVOCATION_FAILED",
        run_id=run.run_id, to_stage=OrchestrationStage.PROPOSING,
        from_stage=OrchestrationStage.PROPOSING,
        created_at=run.created_at,
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        event_type="STAGE_INVOCATION_ABANDONED",
        run_id=run.run_id, to_stage=OrchestrationStage.PROPOSING,
        from_stage=OrchestrationStage.PROPOSING,
        created_at=run.created_at,
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        event_type="STAGE_INVOCATION_HUMAN_REQUIRED",
        run_id=run.run_id, to_stage=OrchestrationStage.PROPOSING,
        from_stage=OrchestrationStage.PROPOSING,
        created_at=run.created_at,
    ))
    projection = service.project("autonomy")
    point = projection.series[1].points[0]
    assert point.value == 50.0
    assert point.autonomy_outcomes == {"no_intervention": 1, "operator_needed": 1}


def test_autonomy_returns_no_data_when_completed_run_lacks_intervention_evidence() -> None:
    uow, service = _service()
    run = _run("ambiguous-autonomy", "p1", 1)
    uow.orchestration_runs.save(run)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        event_type="RUN_COMPLETED",
        run_id=run.run_id,
        to_stage=OrchestrationStage.COMPLETED,
        from_stage=OrchestrationStage.IMPLEMENTING,
        created_at=run.created_at,
    ))
    _completed_stage(uow, run)

    projection = service.project("autonomy")

    assert projection.no_data is True
    assert projection.series[0].no_data is True
    assert projection.excluded["unverified_or_incomplete"] == 1


def test_autonomy_recognizes_clean_completed_run_without_explicit_gate_list() -> None:
    uow, service = _service()
    run = _run("clean-autonomous", "p1", 1)
    run.stop_details = {
        "pr1_url": "https://github.com/silverberdi/test/pull/1",
        "pr2_url": "https://github.com/silverberdi/test/pull/2",
        "test_evidence": {"status": "PASSED"},
    }
    uow.orchestration_runs.save(run)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        event_type="RUN_COMPLETED",
        run_id=run.run_id,
        to_stage=OrchestrationStage.COMPLETED,
        from_stage=OrchestrationStage.IMPLEMENTING,
        created_at=run.created_at,
    ))
    _completed_stage(uow, run)

    projection = service.project("autonomy")

    assert projection.no_data is False
    assert projection.series[1].points[0].value == 100.0
    assert projection.excluded.get("unverified_or_incomplete", 0) == 0


def test_autonomy_projection_exposes_clean_recovered_and_operator_outcomes() -> None:
    uow, service = _service()
    clean = _run("outcome-clean", "p1", 1)
    recovered = _run("outcome-recovered", "p1", 1)
    operator = _run("outcome-operator", "p2", 1)
    clean.stop_details = {"resolved_human_gates": []}
    recovered.stop_details = {"resolved_human_gates": []}
    operator.stop_details = {"resolved_human_gates": [{"gate_id": "gate-1", "response": "retry", "type": "technical", "stage": "IMPLEMENTING"}]}
    for run in (clean, recovered, operator):
        uow.orchestration_runs.save(run)
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=run.run_id,
            from_stage=OrchestrationStage.IMPLEMENTING,
            to_stage=OrchestrationStage.COMPLETED,
            event_type="RUN_COMPLETED",
            created_at=run.updated_at,
        ))
        _completed_stage(uow, run)
    for kind in ("SRE_UNBLOCKER_ATTEMPTED", "SRE_UNBLOCKER_RESOLVED"):
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=recovered.run_id,
            from_stage=OrchestrationStage.IMPLEMENTING,
            to_stage=OrchestrationStage.IMPLEMENTING,
            event_type=kind,
            created_at=recovered.updated_at,
            transition_key=f"sre-unblocker:{'attempt' if kind.endswith('ATTEMPTED') else 'resolved'}:sre-1",
            evidence_references={"stage": "IMPLEMENTING", "intervention_id": "sre-1"},
        ))

    projection = service.project("autonomy")
    points = {series.project_id: series.points[0] for series in projection.series if series.project_id}

    assert points["p1"].value == 100.0
    assert points["p1"].autonomy_outcomes == {
        "no_intervention": 1, "autonomous_recovery": 1,
    }
    assert points["p2"].value == 0.0
    assert points["p2"].autonomy_outcomes == {"operator_needed": 1}


def test_autonomy_counts_governance_as_one_non_autonomous_stage() -> None:
    uow, service = _service()
    run = _run("governance-5-of-6", "p1", 1)
    run.stop_details = {"resolved_human_gates": [{
        "gate_id": "scope-1", "response": "approved", "type": "governance", "stage": "PROPOSING",
    }]}
    uow.orchestration_runs.save(run)
    stages = [OrchestrationStage.EXPLORING, OrchestrationStage.PROPOSING, OrchestrationStage.IMPLEMENTING,
              OrchestrationStage.VERIFYING, OrchestrationStage.CODE_REVIEW, OrchestrationStage.PR_PREPARED,
              OrchestrationStage.COMPLETED]
    for stage in stages:
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=run.run_id, from_stage=stage, to_stage=stage,
            event_type="STAGE_INVOCATION_COMPLETED", created_at=run.created_at,
            evidence_references={"status": "COMPLETE"},
        ))

    point = service.project("autonomy").series[1].points[0]

    assert point.value == 100.0
    assert point.autonomy_outcomes == {"no_intervention": 5, "governance_authorization": 1}
    assert point.eligible_stage_count == 5
    assert point.autonomous_stage_count == 5


def test_confirmed_external_rescue_excludes_only_stage_and_exposes_actor() -> None:
    uow, service = _service()
    run = _run("external-rescue", "p1", 1)
    run.stop_details = {"resolved_human_gates": []}
    uow.orchestration_runs.save(run)
    for stage in (OrchestrationStage.EXPLORING, OrchestrationStage.IMPLEMENTING):
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=run.run_id, from_stage=stage, to_stage=stage,
            event_type="STAGE_INVOCATION_COMPLETED", created_at=run.updated_at,
            evidence_references={"status": "COMPLETE"},
        ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.COMPLETED,
        to_stage=OrchestrationStage.COMPLETED, event_type="RUN_COMPLETED",
        created_at=run.updated_at,
    ))
    ExternalRunInterventionTelemetryService(uow).register(
        project_id="p1", run_id=run.run_id, stage="IMPLEMENTING",
        idempotency_id="rescue-1", attempt_id=None, actor="sre@example.com",
        declared_agent="antigravity", reason="dependency stalled", action="repair",
        evidence={"result_run_id": run.run_id, "result_stage": "IMPLEMENTING", "result_status": "SUCCESS"},
    )

    point = service.project("autonomy").series[1].points[0]
    assert point.value == 50.0
    assert point.autonomy_outcomes["external_rescue"] == 1
    assert point.actor_breakdown == {"sre@example.com": 1}
    assert "external_rescue_actor:sre@example.com" not in point.autonomy_outcomes
    assert point.autonomy_outcomes["no_intervention"] == 1


def test_external_attempt_does_not_become_watchdog_or_external_rescue() -> None:
    uow, service = _service()
    run = _run("external-attempt", "p1", 1)
    run.stop_details = {"resolved_human_gates": []}
    uow.orchestration_runs.save(run)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING, event_type="STAGE_INVOCATION_COMPLETED",
        created_at=run.updated_at, evidence_references={"status": "COMPLETE"},
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.COMPLETED,
        to_stage=OrchestrationStage.COMPLETED, event_type="RUN_COMPLETED",
        created_at=run.updated_at,
    ))
    ExternalRunInterventionTelemetryService(uow).register(
        project_id="p1", run_id=run.run_id, stage="IMPLEMENTING",
        idempotency_id="attempt-1", actor="operator@example.com", reason="inspect",
        action="read logs", evidence={},
    )
    point = service.project("autonomy").series[1].points[0]
    assert "external_rescue" not in point.autonomy_outcomes
    assert point.autonomy_outcomes["external_rescue_attempt"] == 1
    assert "autonomous_recovery" not in point.autonomy_outcomes
    assert point.quality == "partial"
    assert point.source_coverage == "internal_run_linked_only"


def test_external_rescue_time_uses_explicit_interval_and_excludes_effective_work() -> None:
    uow, service = _service()
    run = _run("external-rescue-time", "p1", 1)
    uow.orchestration_runs.save(run)
    start = run.created_at + timedelta(minutes=1)
    end = start + timedelta(minutes=3)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING, event_type="STAGE_INVOCATION_STARTED",
        created_at=run.created_at, evidence_references={"attempt_id": "attempt-time"},
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING, event_type="STAGE_INVOCATION_COMPLETED",
        created_at=run.updated_at, evidence_references={"attempt_id": "attempt-time", "status": "COMPLETE", "duration_ms": 60000},
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.COMPLETED,
        to_stage=OrchestrationStage.COMPLETED, event_type="RUN_COMPLETED", created_at=run.updated_at,
    ))
    ExternalRunInterventionTelemetryService(uow).register(
        project_id="p1", run_id=run.run_id, stage="IMPLEMENTING", idempotency_id="rescue-time",
        actor="sre@example.com", reason="repair", action="repair", evidence={
            "result_run_id": run.run_id, "result_stage": "IMPLEMENTING", "result_status": "SUCCESS",
            "start_at": start.isoformat(), "end_at": end.isoformat(),
        },
    )
    projection = service.project("time")
    rescue = next(series for series in projection.series if series.measure_id == "external_rescue_wait" and series.project_id == "p1")
    effective = next(series for series in projection.series if series.measure_id == "effective_work" and series.project_id == "p1")
    assert rescue.points[0].value == 3.0
    assert rescue.points[0].category_values == {"external_rescue_wait": 3.0}
    assert effective.points[0].value == 1.0


def test_external_rescue_incomplete_interval_is_no_data() -> None:
    uow, service = _service()
    run = _run("external-rescue-no-data", "p1", 1)
    run.stop_details = {"resolved_human_gates": []}
    uow.orchestration_runs.save(run)
    _completed_stage(uow, run)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.COMPLETED,
        to_stage=OrchestrationStage.COMPLETED, event_type="RUN_COMPLETED", created_at=run.updated_at,
    ))
    ExternalRunInterventionTelemetryService(uow).register(
        project_id="p1", run_id=run.run_id, stage="IMPLEMENTING", idempotency_id="rescue-no-data",
        actor="sre@example.com", reason="repair", action="repair", evidence={
            "result_run_id": run.run_id, "result_stage": "IMPLEMENTING", "result_status": "SUCCESS",
            "start_at": run.created_at.isoformat(),
        },
    )
    projection = service.project("time")
    rescue = next(series for series in projection.series if series.measure_id == "external_rescue_wait" and series.project_id == "p1")
    assert rescue.no_data is True
    assert "rescate_externo_sin_intervalo_completo" in projection.excluded


def test_autonomy_excludes_contradictory_evidence_fail_closed() -> None:
    uow, service = _service()
    run = _run("ambiguous-outcome", "p1", 1)
    run.stop_details = {"resolved_human_gates": []}
    uow.orchestration_runs.save(run)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING, event_type="INTERVENTION_AMBIGUOUS",
        created_at=run.created_at,
    ))
    _completed_stage(uow, run)

    projection = service.project("autonomy")

    assert projection.no_data is True
    assert projection.excluded == {"unverified_or_incomplete": 1}


def test_reprojection_is_stable_and_includes_project_represented_by_runs() -> None:
    uow, service = _service()
    run = _run("unregistered-project", "boxio", 1)
    run.stop_details = {"resolved_human_gates": []}
    uow.orchestration_runs.save(run)
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING, event_type="STAGE_INVOCATION_COMPLETED",
        created_at=run.created_at, evidence_references={"status": "COMPLETE"},
    ))
    before = (uow.orchestration_runs.list_runs(), uow.orchestration_stage_events.list_by_run(run.run_id))

    first = service.project("autonomy").model_dump(mode="json")
    second = service.project("autonomy").model_dump(mode="json")
    after = (uow.orchestration_runs.list_runs(), uow.orchestration_stage_events.list_by_run(run.run_id))

    assert first == second
    assert any(series.project_id == "boxio" for series in service.project("autonomy").series)
    assert before == after


def test_temporal_telemetry_respects_custom_window_days() -> None:
    uow, service = _service()
    projection_7 = service.project("autonomy", window_days=7)
    assert len(projection_7.axis) == 7
    assert projection_7.window_days == 7
    assert projection_7.granularity == "daily"

    projection_14 = service.project("autonomy", window_days=14)
    assert len(projection_14.axis) == 14
    assert projection_14.window_days == 14
    assert projection_14.granularity == "daily"

    projection_90 = service.project("autonomy", window_days=90)
    assert projection_90.window_days == 90
    assert projection_90.granularity == "weekly"
    assert len(projection_90.axis) >= 13


def test_dashboard_service_overview_passes_window_days() -> None:
    from minime.services.dashboard_service import OperationsDashboardService

    uow, _ = _service()
    dashboard_svc = OperationsDashboardService(uow)
    overview = dashboard_svc.get_overview(window_days=7)
    assert len(overview.temporal_telemetry["autonomy"].axis) == 7


def test_autonomous_watchdog_recovery_is_not_classified_as_operator_needed() -> None:
    from minime.domain.enums import OperatorActionStatus, OperatorActionType
    from minime.domain.models import OperatorActionRecord

    uow, service = _service()
    run = _run("auto-recovery-run", "p1", 1)
    run.stop_details = {"resolved_human_gates": []}
    uow.orchestration_runs.save(run)

    # Autonomous system retry action
    action = OperatorActionRecord(
        action_request_id="action-auto-1",
        project_id="p1",
        change_name="change-1",
        run_id=run.run_id,
        action_type=OperatorActionType.RETRY,
        actor_identity="system:watchdog_autonomous",
        source_interface="watchdog",
        precondition_stage="IMPLEMENTING",
        status=OperatorActionStatus.COMPLETED,
        parameters_json={"stage": "implementing"},
    )
    uow.operator_actions.save(action)

    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.COMPLETED,
        event_type="RUN_COMPLETED",
        created_at=run.updated_at,
    ))
    _completed_stage(uow, run)
    for kind in ("SRE_UNBLOCKER_ATTEMPTED", "SRE_UNBLOCKER_RESOLVED"):
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=run.run_id,
            from_stage=OrchestrationStage.IMPLEMENTING,
            to_stage=OrchestrationStage.IMPLEMENTING,
            event_type=kind,
            created_at=run.updated_at,
            transition_key=f"sre-watchdog:{'attempt' if kind.endswith('ATTEMPTED') else 'resolved'}:watchdog-1",
            evidence_references={"stage": "IMPLEMENTING", "intervention_id": "watchdog-1", "status": "RESOLVED"},
        ))

    projection = service.project("autonomy")
    points = {series.project_id: series.points[0] for series in projection.series if series.project_id and series.points}

    assert points["p1"].value == 100.0
    assert points["p1"].autonomy_outcomes == {
        "autonomous_recovery": 1,
    }
    assert points["p1"].autonomy_outcomes.get("operator_needed", 0) == 0
