"""Focused tests for request-scoped batch reads and N+1 elimination in Dashboard overview."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from minime.services.dashboard_service import OperationsDashboardService
from minime.services.systemd_scheduler_observer import SystemdSchedulerObserver


class _CountingRepo:
    def __init__(self, *, items=None, by_project=None, by_run=None, support_batch_runs=True):
        self._items = items if items is not None else []
        self._by_project = by_project if by_project is not None else {}
        self._by_run = by_run if by_run is not None else {}
        self._support_batch_runs = support_batch_runs
        self.calls: dict[str, int] = defaultdict(int)

    def list_all(self):
        self.calls["list_all"] += 1
        return list(self._items)

    def list_runs(self):
        self.calls["list_runs"] += 1
        return list(self._items)

    def list_active_jobs(self):
        self.calls["list_active_jobs"] += 1
        return []

    def get_by_job_id(self, job_id: str):
        self.calls["get_by_job_id"] += 1
        return None

    def list_by_project(self, project_id: str, limit: int | None = None):
        self.calls["list_by_project"] += 1
        rows = list(self._by_project.get(project_id, []))
        return rows[:limit] if limit is not None else rows

    def list_by_run(self, run_id: str, limit: int | None = None):
        self.calls["list_by_run"] += 1
        rows = list(self._by_run.get(run_id, []))
        return rows[:limit] if limit is not None else rows

    def __getattr__(self, name: str):
        if name == "list_by_runs" and self._support_batch_runs:
            def _batch(run_ids):
                self.calls["list_by_runs"] += 1
                return {rid: list(self._by_run.get(rid, [])) for rid in run_ids}
            return _batch
        raise AttributeError(name)


def _make_uow(now: datetime, *, support_batch_runs: bool = True):
    projects = [
        SimpleNamespace(project_id="proj-a", display_name="Alfa", status="ACTIVE"),
        SimpleNamespace(project_id="proj-b", display_name="Beta", status="ACTIVE"),
    ]
    runs = []
    stage_events = {}
    operator_actions = {}
    jobs = defaultdict(list)
    reservations = defaultdict(list)
    ledger = defaultdict(list)

    for idx in range(6):
        pid = "proj-a" if idx < 3 else "proj-b"
        rid = f"run-{idx}"
        jid = f"job-{idx}"
        res_id = f"res-{idx}"
        created = now - timedelta(minutes=30)
        completed = now - timedelta(minutes=5)
        runs.append(
            SimpleNamespace(
                run_id=rid,
                project_id=pid,
                change_name=f"chg-{idx}",
                active_job_id=jid,
                current_stage="COMPLETED",
                stop_outcome="COMPLETED",
                stop_reason=None,
                human_gate=None,
                current_executor="codex",
                candidate_sha="abc12345",
                stop_details={"resolved_human_gates": []},
                is_active=False,
                created_at=created,
                updated_at=completed,
                completed_at=completed,
            )
        )
        jobs[pid].append(SimpleNamespace(job_id=jid, status="COMPLETED", attempt_count=1))
        reservations[pid].append(SimpleNamespace(reservation_id=res_id, run_id=rid))
        stage_events[rid] = [
            SimpleNamespace(
                event_id=f"ev-{idx}-1",
                run_id=rid,
                event_type="STAGE_INVOCATION_STARTED",
                to_stage="APPLY",
                created_at=created + timedelta(minutes=1),
                evidence_references={"stage": "APPLY", "status": "RUNNING"},
            ),
            SimpleNamespace(
                event_id=f"ev-{idx}-2",
                run_id=rid,
                event_type="STAGE_INVOCATION_COMPLETED",
                to_stage="APPLY",
                created_at=completed,
                evidence_references={"stage": "APPLY", "status": "COMPLETE"},
            ),
        ]
        operator_actions[rid] = []
        ledger[pid].append(
            SimpleNamespace(
                id=f"led-{idx}",
                project_id=pid,
                job_id=jid,
                reservation_id=res_id,
                change_id=f"chg-{idx}",
                provider="deepseek",
                billing_origin="deepseek_direct",
                canonical_model_identity="deepseek-chat",
                stage="APPLY",
                amount_usd=Decimal("0.10"),
                entry_type="SETTLEMENT",
                usage_identity=f"u-{idx}",
                observed_at=completed,
                created_at=completed,
            )
        )

    return SimpleNamespace(
        projects=_CountingRepo(items=projects),
        orchestration_runs=_CountingRepo(items=runs),
        changes=_CountingRepo(by_project={}),
        jobs=_CountingRepo(by_project=jobs),
        reviews=_CountingRepo(by_project={}),
        audits=_CountingRepo(by_project={}),
        provider_health=_CountingRepo(items=[]),
        budget_reservations=_CountingRepo(by_project=reservations),
        budget_ledger=_CountingRepo(by_project=ledger),
        orchestration_stage_events=_CountingRepo(
            by_run=stage_events, support_batch_runs=support_batch_runs
        ),
        operator_actions=_CountingRepo(
            by_run=operator_actions, support_batch_runs=support_batch_runs
        ),
        scheduler_control=SimpleNamespace(get_state=lambda: SimpleNamespace(mode="RUN")),
        worktree_ownership=SimpleNamespace(list_active=lambda: []),
        managed_repositories=SimpleNamespace(list_all=lambda: []),
        telemetry_events=SimpleNamespace(count_denied=lambda: 0),
    )


class _NoopObserver(SystemdSchedulerObserver):
    def observe(self):
        from minime.services.dashboard_service import SchedulerServiceStatusDTO
        return SchedulerServiceStatusDTO()


def test_dashboard_overview_eliminates_n_plus_1_and_preserves_parity():
    now = datetime.now(UTC)
    batch_uow = _make_uow(now, support_batch_runs=True)
    fallback_uow = _make_uow(now, support_batch_runs=False)

    batch_overview = OperationsDashboardService(
        batch_uow, scheduler_observer=_NoopObserver()
    ).get_overview(project_id="proj-a", window_days=30)
    fallback_overview = OperationsDashboardService(
        fallback_uow, scheduler_observer=_NoopObserver()
    ).get_overview(project_id="proj-a", window_days=30)

    assert batch_overview.cost == fallback_overview.cost
    assert batch_overview.settled_cost == fallback_overview.settled_cost
    assert batch_overview.temporal_telemetry == fallback_overview.temporal_telemetry

    assert batch_uow.projects.calls["list_all"] == 1
    assert batch_uow.orchestration_runs.calls["list_runs"] == 1
    assert batch_uow.budget_ledger.calls["list_by_project"] == 2
    assert batch_uow.orchestration_stage_events.calls["list_by_runs"] == 1
    assert batch_uow.orchestration_stage_events.calls["list_by_run"] == 0
    assert batch_uow.operator_actions.calls["list_by_runs"] == 1
    assert batch_uow.operator_actions.calls["list_by_run"] == 0


def test_dashboard_overview_has_no_cross_request_stale_cache():
    now = datetime.now(UTC)
    uow = _make_uow(now, support_batch_runs=True)
    service = OperationsDashboardService(uow, scheduler_observer=_NoopObserver())

    first = service.get_overview(project_id="proj-a", window_days=30)
    assert Decimal(first.settled_cost.total_usd) == Decimal("0.6")

    # Commit a new ledger entry before the second request
    uow.budget_ledger._by_project["proj-a"].append(
        SimpleNamespace(
            id="led-new",
            project_id="proj-a",
            job_id="job-0",
            reservation_id="res-0",
            change_id="chg-0",
            provider="deepseek",
            billing_origin="deepseek_direct",
            canonical_model_identity="deepseek-chat",
            stage="VERIFY",
            amount_usd=Decimal("0.25"),
            entry_type="SETTLEMENT",
            usage_identity="u-new",
            observed_at=now,
            created_at=now,
        )
    )
    second = service.get_overview(project_id="proj-a", window_days=30)
    assert Decimal(second.settled_cost.total_usd) == Decimal("0.85")
