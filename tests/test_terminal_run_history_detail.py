"""Change-scoped tests for the terminal Run history detail projection."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from minime.domain.enums import OrchestrationStage, OrchestrationStopOutcome
from minime.domain.models import BudgetLedgerEntry, OrchestrationRun, OrchestrationStageEvent
from minime.services.terminal_run_history_detail_service import TerminalRunHistoryDetailService
from tests.conftest import InMemoryPersistenceUnitOfWork


NOW = datetime(2026, 12, 31, 15, 0, tzinfo=UTC)


def run_fixture(*, run_id: str = "run-1", project_id: str = "project-1", outcome: OrchestrationStopOutcome = OrchestrationStopOutcome.COMPLETED) -> OrchestrationRun:
    return OrchestrationRun(
        run_id=run_id, project_id=project_id, change_name=f"change-{run_id}", base_sha="a" * 40,
        current_stage=OrchestrationStage.COMPLETED, stop_outcome=outcome, is_active=False,
        created_at=NOW - timedelta(seconds=10), updated_at=NOW,
        stop_details={"job_ids": [f"job-{run_id}"]},
    )


def event(run: OrchestrationRun, event_type: str, *, stage: str = "IMPLEMENTING", **refs: object) -> OrchestrationStageEvent:
    return OrchestrationStageEvent(
        run_id=run.run_id, from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage(stage), event_type=event_type,
        created_at=run.created_at, evidence_references={"stage": stage, **refs},
    )


def service_with_run(run: OrchestrationRun) -> tuple[InMemoryPersistenceUnitOfWork, TerminalRunHistoryDetailService]:
    uow = InMemoryPersistenceUnitOfWork()
    uow.orchestration_runs.save(run)
    return uow, TerminalRunHistoryDetailService(uow)


def test_scope_rejects_active_missing_and_cross_project_runs() -> None:
    uow = InMemoryPersistenceUnitOfWork()
    active = OrchestrationRun(run_id="active", project_id="p1", change_name="c", base_sha="a" * 40)
    uow.orchestration_runs.save(active)
    service = TerminalRunHistoryDetailService(uow)
    assert service.project("p1", "active") is None
    assert service.project("p1", "missing") is None
    assert service.project("p2", "active") is None


def test_terminal_detail_composes_measured_summary_and_stage() -> None:
    run = run_fixture()
    uow, service = service_with_run(run)
    uow.orchestration_stage_events.save(event(run, "STAGE_INVOCATION_COMPLETED", stage_duration_ms=4000, attempt_id="a1"))
    uow.orchestration_stage_events.save(event(run, "HUMAN_GATE_WAIT_RESOLVED", interval_type="human_gate_wait", stage_duration_ms=2000))
    detail = service.project(run.project_id, run.run_id)
    assert detail is not None
    assert detail["summary"]["total_duration_ms"] == 10000
    assert detail["summary"]["effective_duration_ms"] == 4000
    assert detail["summary"]["wait_duration_ms"] == 2000
    assert detail["stages"][0]["evidence"] == [{"reference": "a1"}]
    assert detail["data_quality"]["time"] == "complete"


def test_interventions_preserve_sources_and_dedupe_external_rescue() -> None:
    run = run_fixture()
    run.stop_details["external_rescues"] = [{"rescue_id": "rescue-1", "confirmed": True, "source": "issue-836", "stage": "IMPLEMENTING"}]
    uow, service = service_with_run(run)
    uow.orchestration_stage_events.save(event(run, "SRE_UNBLOCKER_RESOLVED", intervention_id="watchdog-1", source="watchdog"))
    uow.orchestration_stage_events.save(event(run, "EXTERNAL_RESCUE_CONFIRMED", intervention_id="rescue-1", source="issue-836"))
    detail = service.project(run.project_id, run.run_id)
    assert detail is not None
    rescues = [item for item in detail["interventions"] if item["category"] == "external_rescue"]
    assert len(rescues) == 1
    assert rescues[0]["source"] == "issue-836"
    assert any(item["category"] == "watchdog_recovery" and item["source"] == "watchdog" for item in detail["interventions"])


def test_usage_is_run_linked_deduplicated_and_fail_closed() -> None:
    run = run_fixture()
    uow, service = service_with_run(run)
    for identity, amount, model in (("u1", "1.25", "model-a"), ("u1", "1.25", "model-a"), ("u2", "2.00", "model-b")):
        uow.budget_ledger.save(BudgetLedgerEntry(
            project_id=run.project_id, job_id="job-run-1", change_id=run.change_name,
            provider="provider", role="execution", canonical_model_identity=model,
            total_tokens=100, amount_usd=Decimal(amount), entry_type="SETTLEMENT",
            usage_identity=identity,
        ))
    detail = service.project(run.project_id, run.run_id)
    assert detail is not None
    assert detail["usage"]["total_tokens"] == 200
    assert detail["usage"]["total_cost_usd"] == "3.25"
    assert len(detail["usage"]["by_provider_model"]) == 2


def test_usage_does_not_fall_back_to_change_name_without_run_job_identity() -> None:
    run = run_fixture()
    run.stop_details = {}
    uow, service = service_with_run(run)
    uow.budget_ledger.save(BudgetLedgerEntry(
        project_id=run.project_id, job_id="another-run-job", change_id=run.change_name,
        provider="provider", role="execution", canonical_model_identity="model-a",
        total_tokens=100, amount_usd=Decimal("1.25"), entry_type="SETTLEMENT",
        usage_identity="other-run-usage",
    ))

    detail = service.project(run.project_id, run.run_id)

    assert detail is not None
    assert detail["usage"] == {
        "quality": "sin dato", "total_tokens": None, "total_cost_usd": None,
        "by_provider_model": [],
    }


def test_bar_is_omitted_for_missing_or_contradictory_intervals() -> None:
    run = run_fixture(run_id="partial")
    uow, service = service_with_run(run)
    detail = service.project(run.project_id, run.run_id)
    assert detail is not None and detail["time_bar"] is None
    uow.orchestration_stage_events.save(event(run, "STAGE_INVOCATION_COMPLETED", stage_duration_ms=20000))
    detail = service.project(run.project_id, run.run_id)
    assert detail is not None and detail["time_bar"] is None


@pytest.mark.parametrize("outcome", [OrchestrationStopOutcome.COMPLETED, OrchestrationStopOutcome.FAILED, OrchestrationStopOutcome.CANCELLED])
def test_completed_failed_and_cancelled_runs_are_projectable(outcome: OrchestrationStopOutcome) -> None:
    run = run_fixture(run_id=outcome.value.lower(), outcome=outcome)
    uow, service = service_with_run(run)
    detail = service.project(run.project_id, run.run_id)
    assert detail is not None
    assert detail["status"] == outcome.value
