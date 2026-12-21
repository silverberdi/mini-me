"""Focused tests for reconcilable settled-cost projection and non-averaging cost telemetry."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

from minime.services.settled_cost_projection import UNATTRIBUTED_LABEL, SettledCostProjectionService
from minime.services.temporal_multiseries_telemetry_service import (
    TemporalMultiseriesTelemetryService,
)


class _Repo:
    def __init__(self, items):
        self._items = items

    def list_all(self):
        return list(self._items)

    def list_runs(self):
        return list(self._items)


class _ScopedRepo:
    def __init__(self, by_project):
        self._by_project = by_project

    def list_by_project(self, project_id):
        return list(self._by_project.get(project_id, []))


def _make_uow(now: datetime):
    projects = [
        SimpleNamespace(project_id="proj-a", display_name="Proyecto Alfa"),
        SimpleNamespace(project_id="proj-b", display_name="Proyecto Beta"),
    ]
    runs = [
        SimpleNamespace(
            run_id="run-1",
            project_id="proj-a",
            change_name="chg-1",
            active_job_id="job-1",
            current_stage="COMPLETED",
            stop_outcome="COMPLETED",
            is_active=False,
            completed_at=now,
            updated_at=now,
            created_at=now,
        ),
        SimpleNamespace(
            run_id="run-2",
            project_id="proj-b",
            change_name="chg-2",
            active_job_id="job-2",
            current_stage="FAILED",
            stop_outcome="FAILED",
            is_active=False,
            completed_at=now,
            updated_at=now,
            created_at=now,
        ),
    ]
    jobs = {
        "proj-a": [SimpleNamespace(job_id="job-1", attempt_count=2)],
        "proj-b": [SimpleNamespace(job_id="job-2", attempt_count=1)],
    }
    reservations = {
        "proj-a": [SimpleNamespace(reservation_id="res-1", run_id="run-1")],
        "proj-b": [SimpleNamespace(reservation_id="res-2", run_id="run-2")],
    }
    ledger = {
        "proj-a": [
            SimpleNamespace(
                id="e1",
                project_id="proj-a",
                job_id="job-1",
                reservation_id="res-1",
                change_id="chg-1",
                provider="deepseek",
                canonical_model_identity="deepseek-chat",
                stage="APPLY",
                amount_usd=Decimal("0.123456"),
                entry_type="SETTLEMENT",
                usage_identity="u-1",
                observed_at=now,
                created_at=now,
            ),
            # Billed retry on the same run/stage
            SimpleNamespace(
                id="e2",
                project_id="proj-a",
                job_id="job-1",
                reservation_id="res-1",
                change_id="chg-1",
                provider="deepseek",
                canonical_model_identity="deepseek-chat",
                stage="APPLY",
                amount_usd=Decimal("0.050000"),
                entry_type="SETTLEMENT",
                usage_identity="u-2",
                observed_at=now,
                created_at=now,
            ),
            # Duplicate usage_identity must not be counted twice
            SimpleNamespace(
                id="e2-dup",
                project_id="proj-a",
                job_id="job-1",
                reservation_id="res-1",
                change_id="chg-1",
                provider="deepseek",
                canonical_model_identity="deepseek-chat",
                stage="APPLY",
                amount_usd=Decimal("0.050000"),
                entry_type="SETTLEMENT",
                usage_identity="u-2",
                observed_at=now,
                created_at=now,
            ),
            # Explicit zero entry
            SimpleNamespace(
                id="e3",
                project_id="proj-a",
                job_id="job-1",
                reservation_id="res-1",
                change_id="chg-1",
                provider="deepseek",
                canonical_model_identity="deepseek-chat",
                stage="VERIFY",
                amount_usd=Decimal("0"),
                entry_type="SETTLEMENT",
                usage_identity="u-3",
                observed_at=now,
                created_at=now,
            ),
        ],
        "proj-b": [
            # Failed run with charge
            SimpleNamespace(
                id="e4",
                project_id="proj-b",
                job_id="job-2",
                reservation_id="res-2",
                change_id="chg-2",
                provider="openrouter",
                canonical_model_identity="openai/gpt-4o-mini",
                stage="PROPOSE",
                amount_usd=Decimal("0.200000"),
                entry_type="SETTLEMENT",
                usage_identity="u-4",
                observed_at=now,
                created_at=now,
            ),
            # Unattributed stage
            SimpleNamespace(
                id="e5",
                project_id="proj-b",
                job_id="job-2",
                reservation_id="res-2",
                change_id="chg-2",
                provider="openrouter",
                canonical_model_identity="openai/gpt-4o-mini",
                stage="LEGACY_OPENROUTER",
                amount_usd=Decimal("0.025000"),
                entry_type="SETTLEMENT",
                usage_identity="u-5",
                observed_at=now,
                created_at=now,
            ),
        ],
    }
    return SimpleNamespace(
        projects=_Repo(projects),
        orchestration_runs=_Repo(runs),
        jobs=_ScopedRepo(jobs),
        budget_reservations=_ScopedRepo(reservations),
        budget_ledger=_ScopedRepo(ledger),
        orchestration_stage_events=_ScopedRepo({}),
        watchdog_interventions=_ScopedRepo({}),
    )


def test_settled_cost_reconciles_unique_ledger_charges_and_preserves_unattributed():
    now = datetime.now(UTC)
    uow = _make_uow(now)
    projection = SettledCostProjectionService(uow).project(window_days=30)

    assert projection.status == "available"
    assert projection.has_unattributed is True
    expected_total = Decimal("0.123456") + Decimal("0.05") + Decimal("0") + Decimal("0.2") + Decimal("0.025")
    assert Decimal(projection.total_usd) == expected_total
    assert sum(Decimal(item.total_usd) for item in projection.by_project) == expected_total
    assert sum(Decimal(item.total_usd) for item in projection.by_model) == expected_total
    assert sum(Decimal(item.amount_usd) for item in projection.details) == expected_total

    assert any(item.stage == UNATTRIBUTED_LABEL and Decimal(item.amount_usd) == Decimal("0.025") for item in projection.details)
    assert any(item.run_status == "FAILED" and Decimal(item.amount_usd) == Decimal("0.2") for item in projection.details)
    assert any(item.is_retry for item in projection.details)


def test_settled_cost_empty_ledger_is_no_data_and_explicit_zero_is_available():
    now = datetime.now(UTC)
    empty_uow = SimpleNamespace(
        projects=_Repo([SimpleNamespace(project_id="proj-a", display_name="Alfa")]),
        orchestration_runs=_Repo([]),
        budget_ledger=_ScopedRepo({"proj-a": []}),
    )
    empty_proj = SettledCostProjectionService(empty_uow).project(window_days=30)
    assert empty_proj.status == "no_data"
    assert empty_proj.details == []

    zero_uow = SimpleNamespace(
        projects=_Repo([SimpleNamespace(project_id="proj-a", display_name="Alfa")]),
        orchestration_runs=_Repo([]),
        budget_ledger=_ScopedRepo(
            {
                "proj-a": [
                    SimpleNamespace(
                        id="z1",
                        project_id="proj-a",
                        job_id="j1",
                        reservation_id="r1",
                        change_id="c1",
                        provider="deepseek",
                        canonical_model_identity="deepseek-chat",
                        stage="APPLY",
                        amount_usd=Decimal("0"),
                        entry_type="SETTLEMENT",
                        usage_identity="uz-1",
                        observed_at=now,
                        created_at=now,
                    )
                ]
            }
        ),
    )
    zero_proj = SettledCostProjectionService(zero_uow).project(window_days=30)
    assert zero_proj.status == "available"
    assert zero_proj.total_usd == "0"


def test_temporal_telemetry_cost_sums_instead_of_averaging():
    now = datetime.now(UTC)
    uow = _make_uow(now)
    telemetry = TemporalMultiseriesTelemetryService(uow).project(dimension="cost", window_days=30)
    global_series = next(s for s in telemetry.series if s.series_id == "global")
    assert global_series.points
    assert Decimal(str(global_series.points[-1].value)) == Decimal("0.398456")
