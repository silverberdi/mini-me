"""Focused tests for StageBottleneckService (Issue #768)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from minime.services.stage_bottleneck_service import StageBottleneckService


class _ListRepo:
    def __init__(self, items):
        self._items = list(items)

    def list_all(self):
        return list(self._items)

    def list_runs(self):
        return list(self._items)


class _BatchEventRepo:
    def __init__(self, by_run):
        self._by_run = by_run
        self.list_by_runs_calls = 0
        self.list_by_run_calls = 0

    def list_by_runs(self, run_ids):
        self.list_by_runs_calls += 1
        return {rid: list(self._by_run.get(rid, [])) for rid in run_ids}

    def list_by_run(self, run_id):
        self.list_by_run_calls += 1
        return list(self._by_run.get(run_id, []))


def _make_uow(now: datetime):
    projects = [
        SimpleNamespace(project_id="proj-a", display_name="Proyecto Alfa"),
        SimpleNamespace(project_id="proj-b", display_name="Proyecto Beta"),
    ]
    runs = [
        # Run 1 (proj-a): 2m dispatch wait, IMPLEMENTING [0..10m] with 4m effective work (overlapping 2m+3m merged to 4m),
        # 2m capacity wait, 1m human approval wait, and 3m uncovered_span. Plus a point-in-time grant ignored.
        SimpleNamespace(
            run_id="run-1",
            project_id="proj-a",
            change_name="chg-1",
            current_stage="COMPLETED",
            created_at=now - timedelta(minutes=30),
            updated_at=now - timedelta(minutes=5),
            completed_at=now - timedelta(minutes=5),
        ),
        # Run 2 (proj-a, concurrent with Run 1): 5m effective work in IMPLEMENTING + 1 contradictory interval (end < start)
        SimpleNamespace(
            run_id="run-2",
            project_id="proj-a",
            change_name="chg-2",
            current_stage="COMPLETED",
            created_at=now - timedelta(minutes=28),
            updated_at=now - timedelta(minutes=10),
            completed_at=now - timedelta(minutes=10),
        ),
        # Run 3 (proj-b): stage without bounds or measured intervals -> unmeasured ("sin medición")
        SimpleNamespace(
            run_id="run-3",
            project_id="proj-b",
            change_name="chg-3",
            current_stage="VERIFYING",
            created_at=now - timedelta(minutes=15),
            updated_at=now - timedelta(minutes=12),
            completed_at=None,
        ),
    ]

    events_by_run = {
        "run-1": [
            # Dispatch wait: -30m -> -28m (2 min)
            SimpleNamespace(event_type="STAGE_TRANSITION", from_stage="ADMITTED", to_stage="IMPLEMENTING", created_at=now - timedelta(minutes=28), evidence_references={}),
            # Effective work overlapping: [-28m..-25m] (3m) and [-26m..-24m] (2m) => merged [-28m..-24m] = 4m
            SimpleNamespace(event_type="STAGE_INVOCATION_STARTED", from_stage=None, to_stage="IMPLEMENTING", created_at=now - timedelta(minutes=28), evidence_references={"attempt_id": "a1", "stage": "IMPLEMENTING"}),
            SimpleNamespace(event_type="STAGE_INVOCATION_STARTED", from_stage=None, to_stage="IMPLEMENTING", created_at=now - timedelta(minutes=26), evidence_references={"attempt_id": "a2", "stage": "IMPLEMENTING"}),
            SimpleNamespace(event_type="STAGE_INVOCATION_COMPLETED", from_stage=None, to_stage="IMPLEMENTING", created_at=now - timedelta(minutes=25), evidence_references={"attempt_id": "a1"}),
            SimpleNamespace(event_type="STAGE_INVOCATION_COMPLETED", from_stage=None, to_stage="IMPLEMENTING", created_at=now - timedelta(minutes=24), evidence_references={"attempt_id": "a2"}),
            # Capacity wait: -24m -> -22m (2m)
            SimpleNamespace(event_type="CAPACITY_WAIT_STARTED", from_stage=None, to_stage=None, created_at=now - timedelta(minutes=24), evidence_references={"wait_id": "w1", "stage": "IMPLEMENTING"}),
            SimpleNamespace(event_type="CAPACITY_WAIT_RESOLVED", from_stage=None, to_stage=None, created_at=now - timedelta(minutes=22), evidence_references={"wait_id": "w1"}),
            # Human approval wait: -22m -> -21m (1m)
            SimpleNamespace(event_type="HUMAN_GATE_WAIT_STARTED", from_stage=None, to_stage=None, created_at=now - timedelta(minutes=22), evidence_references={"gate_id": "g1", "stage": "IMPLEMENTING"}),
            SimpleNamespace(event_type="HUMAN_GATE_WAIT_RESOLVED", from_stage=None, to_stage=None, created_at=now - timedelta(minutes=21), evidence_references={"gate_id": "g1"}),
            # Point-in-time grant without wait start (must NOT add duration)
            SimpleNamespace(event_type="HUMAN_GATE_WAIT_RESOLVED", from_stage=None, to_stage=None, created_at=now - timedelta(minutes=20), evidence_references={"gate_id": "g-grant-only"}),
            # End of IMPLEMENTING at -18m => total bound 10m (-28m..-18m), covered 7m => uncovered_span = 3m
            SimpleNamespace(event_type="STAGE_TRANSITION", from_stage="IMPLEMENTING", to_stage="COMPLETED", created_at=now - timedelta(minutes=18), evidence_references={}),
            SimpleNamespace(event_type="RUN_COMPLETED", from_stage="IMPLEMENTING", to_stage="COMPLETED", created_at=now - timedelta(minutes=18), evidence_references={}),
        ],
        "run-2": [
            SimpleNamespace(event_type="STAGE_INVOCATION_STARTED", from_stage=None, to_stage="IMPLEMENTING", created_at=now - timedelta(minutes=27), evidence_references={"attempt_id": "b1", "stage": "IMPLEMENTING"}),
            SimpleNamespace(event_type="STAGE_INVOCATION_COMPLETED", from_stage=None, to_stage="IMPLEMENTING", created_at=now - timedelta(minutes=22), evidence_references={"attempt_id": "b1"}),
            # Contradictory interval: end before start
            SimpleNamespace(event_type="OBSERVED_WAIT_STARTED", from_stage=None, to_stage=None, created_at=now - timedelta(minutes=15), evidence_references={"wait_id": "bad", "stage": "IMPLEMENTING"}),
            SimpleNamespace(event_type="OBSERVED_WAIT_RESOLVED", from_stage=None, to_stage=None, created_at=now - timedelta(minutes=19), evidence_references={"wait_id": "bad"}),
            SimpleNamespace(event_type="RUN_COMPLETED", from_stage="IMPLEMENTING", to_stage="COMPLETED", created_at=now - timedelta(minutes=10), evidence_references={}),
        ],
        "run-3": [
            SimpleNamespace(event_type="STAGE_TRANSITION", from_stage="ADMITTED", to_stage="VERIFYING", created_at=now - timedelta(minutes=15), evidence_references={}),
        ],
    }

    event_repo = _BatchEventRepo(events_by_run)
    uow = SimpleNamespace(
        projects=_ListRepo(projects),
        orchestration_runs=_ListRepo(runs),
        orchestration_stage_events=event_repo,
        operator_actions=_BatchEventRepo({}),
    )
    return uow, event_repo


def test_stage_bottlenecks_merges_overlaps_excludes_contradictions_and_separates_dispatch():
    now = datetime(2026, 12, 21, 19, 0, tzinfo=UTC)
    uow, event_repo = _make_uow(now)

    proj_a = StageBottleneckService(uow).project(window_days=30, project_id="proj-a")
    assert event_repo.list_by_runs_calls == 1
    assert event_repo.list_by_run_calls == 0
    assert proj_a.unit == "min-run"
    assert proj_a.contradictory_intervals_excluded == 1
    assert proj_a.measured_runs == 2
    assert proj_a.unmeasured_runs == 0

    stages = {s.stage_key: s for s in proj_a.stages}
    assert "DISPATCH" in stages
    assert stages["DISPATCH"].stage_label == "Espera de despacho"
    assert stages["DISPATCH"].other_observed_wait_min == 2.0

    impl = stages["IMPLEMENTING"]
    # 4m (run-1 merged) + 5m (run-2) = 9m effective_work in min-run
    assert impl.effective_work_min == 9.0
    assert impl.capacity_wait_min == 2.0
    assert impl.human_approval_wait_min == 1.0
    assert impl.other_observed_wait_min == 0.0
    assert impl.uncovered_span_min == 3.0
    assert impl.total_min == 15.0
    assert impl.measured_run_count == 2
    assert len(impl.contributions) == 2

    # Global includes run-3 (proj-b) which is unmeasured ("sin medición" outside totals)
    global_view = StageBottleneckService(uow).project(window_days=30)
    assert global_view.total_runs_in_scope == 3
    assert global_view.measured_runs == 2
    assert global_view.unmeasured_runs == 1
    global_stages = {s.stage_key: s for s in global_view.stages}
    assert global_stages["VERIFYING"].total_min == 0.0
    assert global_stages["VERIFYING"].unmeasured_run_count == 1


def test_stage_bottlenecks_project_external_rescue_wait_separately():
    now = datetime(2026, 12, 21, 19, 0, tzinfo=UTC)
    uow, event_repo = _make_uow(now)
    event_repo._by_run["run-1"].extend([
        SimpleNamespace(
            event_type="EXTERNAL_INTERVENTION_RECORDED", from_stage="IMPLEMENTING", to_stage="IMPLEMENTING",
            created_at=now - timedelta(minutes=23), evidence_references={
                "stage": "IMPLEMENTING", "classification": "confirmed", "origin": "external",
                "evidence": {"start_at": (now - timedelta(minutes=21)).isoformat(), "end_at": (now - timedelta(minutes=19)).isoformat()},
            },
        ),
        SimpleNamespace(
            event_type="EXTERNAL_INTERVENTION_RECORDED", from_stage="IMPLEMENTING", to_stage="IMPLEMENTING",
            created_at=now - timedelta(minutes=22), evidence_references={
                "stage": "IMPLEMENTING", "classification": "confirmed", "origin": "external",
                "evidence": {"start_at": (now - timedelta(minutes=20)).isoformat(), "end_at": (now - timedelta(minutes=18)).isoformat()},
            },
        ),
    ])
    projection = StageBottleneckService(uow).project(window_days=30, project_id="proj-a")
    impl = next(stage for stage in projection.stages if stage.stage_key == "IMPLEMENTING")
    assert impl.external_rescue_wait_min == 3.0
    assert impl.human_approval_wait_min == 1.0
    assert impl.effective_work_min == 9.0
    assert any(interval.category == "external_rescue_wait" for contribution in impl.contributions for interval in contribution.intervals)
