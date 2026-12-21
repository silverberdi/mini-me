"""Focused tests for ConfigurationComparisonService (Issue #767)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from minime.services.configuration_comparison_service import (
    ConfigurationComparisonService,
)


class _ListRepo:
    def __init__(self, items):
        self._items = list(items)

    def list_all(self):
        return list(self._items)

    def list_runs(self):
        return list(self._items)


class _ScopedRepo:
    def __init__(self, by_project):
        self._by_project = by_project

    def list_by_project(self, project_id):
        return list(self._by_project.get(project_id, []))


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
        # 1. Config A, cohort bench-1, technical retry on VERIFY -> approved_first_pass, retries billed without double count
        SimpleNamespace(
            run_id="run-cfg-a",
            project_id="proj-a",
            change_name="chg-1",
            active_job_id="job-1",
            current_stage="COMPLETED",
            stop_outcome="COMPLETED",
            is_active=False,
            stop_details={"benchmark_scenario": "bench-1", "pr1_url": "https://github.com/o/r/pull/1"},
            created_at=now - timedelta(minutes=20),
            updated_at=now - timedelta(minutes=5),
            completed_at=now - timedelta(minutes=5),
        ),
        # 2. Config B, cohort bench-1, approved_after_rework
        SimpleNamespace(
            run_id="run-cfg-b",
            project_id="proj-a",
            change_name="chg-2",
            active_job_id="job-2",
            current_stage="COMPLETED",
            stop_outcome="COMPLETED",
            is_active=False,
            stop_details={"benchmark_scenario": "bench-1"},
            created_at=now - timedelta(minutes=30),
            updated_at=now - timedelta(minutes=10),
            completed_at=now - timedelta(minutes=10),
        ),
        # 3. Multi-model mixed run, cohort bench-1
        SimpleNamespace(
            run_id="run-mixed",
            project_id="proj-a",
            change_name="chg-3",
            active_job_id="job-3",
            current_stage="COMPLETED",
            stop_outcome="COMPLETED",
            is_active=False,
            stop_details={"benchmark_scenario": "bench-1"},
            created_at=now - timedelta(minutes=18),
            updated_at=now - timedelta(minutes=3),
            completed_at=now - timedelta(minutes=3),
        ),
        # 4. Cheap run with no_verdict and verified USD 0 settlement (no cohort)
        SimpleNamespace(
            run_id="run-zero-no-verdict",
            project_id="proj-b",
            change_name="chg-4",
            active_job_id="job-4",
            current_stage="COMPLETED",
            stop_outcome="COMPLETED",
            is_active=False,
            stop_details={},
            created_at=now - timedelta(minutes=10),
            updated_at=now - timedelta(minutes=8),
            completed_at=now - timedelta(minutes=8),
        ),
        # 5. Failed run with settled cost -> remains visible with its cost and rejected/no_verdict
        SimpleNamespace(
            run_id="run-failed-cost",
            project_id="proj-b",
            change_name="chg-5",
            active_job_id="job-5",
            current_stage="FAILED",
            stop_outcome="FAILED",
            is_active=False,
            stop_details={},
            created_at=now - timedelta(minutes=12),
            updated_at=now - timedelta(minutes=4),
            completed_at=None,
        ),
        # 6. Run without any settled ledger charge -> goes to unplotted, NOT Y=0
        SimpleNamespace(
            run_id="run-unsettled",
            project_id="proj-a",
            change_name="chg-6",
            active_job_id="job-6",
            current_stage="COMPLETED",
            stop_outcome="COMPLETED",
            is_active=False,
            stop_details={"benchmark_scenario": "bench-1"},
            created_at=now - timedelta(minutes=14),
            updated_at=now - timedelta(minutes=4),
            completed_at=now - timedelta(minutes=4),
        ),
    ]

    events_by_run = {
        "run-cfg-a": [
            SimpleNamespace(
                event_type="STAGE_INVOCATION_STARTED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=15),
                evidence_references={"claim_key": "stage-invocation:run-cfg-a:VERIFY:1", "executor": "codex", "provider_id": "openai", "model_id": "gpt-5"},
            ),
            SimpleNamespace(
                event_type="STAGE_INVOCATION_ABANDONED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=12),
                evidence_references={"claim_key": "stage-invocation:run-cfg-a:VERIFY:1", "status": "ABANDONED"},
            ),
            SimpleNamespace(
                event_type="STAGE_INVOCATION_STARTED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=11),
                evidence_references={"claim_key": "stage-invocation:run-cfg-a:VERIFY:2", "executor": "codex", "provider_id": "openai", "model_id": "gpt-5"},
            ),
            SimpleNamespace(
                event_type="STAGE_INVOCATION_COMPLETED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=6),
                evidence_references={"claim_key": "stage-invocation:run-cfg-a:VERIFY:2", "status": "COMPLETE", "result": {"findings": []}},
            ),
            SimpleNamespace(event_type="RUN_COMPLETED", from_stage="DOC_CLOSING", to_stage="COMPLETED", created_at=now - timedelta(minutes=5), evidence_references={}),
        ],
        "run-cfg-b": [
            SimpleNamespace(
                event_type="STAGE_INVOCATION_STARTED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=25),
                evidence_references={"claim_key": "stage-invocation:run-cfg-b:VERIFY:1", "executor": "agy", "provider_id": "google", "model_id": "gemini-pro"},
            ),
            SimpleNamespace(
                event_type="STAGE_INVOCATION_FAILED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=22),
                evidence_references={"claim_key": "stage-invocation:run-cfg-b:VERIFY:1", "status": "FAILED", "result": {"findings": ["Missing test"]}},
            ),
            SimpleNamespace(event_type="STAGE_TRANSITION", from_stage="VERIFYING", to_stage="IMPLEMENTING", created_at=now - timedelta(minutes=21), evidence_references={}),
            SimpleNamespace(
                event_type="STAGE_INVOCATION_COMPLETED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=11),
                evidence_references={"claim_key": "stage-invocation:run-cfg-b:VERIFY:2", "status": "COMPLETE", "result": {"findings": []}},
            ),
            SimpleNamespace(event_type="RUN_COMPLETED", from_stage="DOC_CLOSING", to_stage="COMPLETED", created_at=now - timedelta(minutes=10), evidence_references={}),
        ],
        "run-mixed": [
            SimpleNamespace(
                event_type="STAGE_INVOCATION_STARTED",
                from_stage=None,
                to_stage="IMPLEMENTING",
                created_at=now - timedelta(minutes=16),
                evidence_references={"claim_key": "stage-invocation:run-mixed:APPLY:1", "executor": "codex", "provider_id": "openai", "model_id": "gpt-5"},
            ),
            SimpleNamespace(
                event_type="STAGE_INVOCATION_STARTED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=8),
                evidence_references={"claim_key": "stage-invocation:run-mixed:VERIFY:1", "executor": "opencode", "provider_id": "openrouter", "model_id": "claude-sonnet"},
            ),
            SimpleNamespace(
                event_type="STAGE_INVOCATION_COMPLETED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=4),
                evidence_references={"claim_key": "stage-invocation:run-mixed:VERIFY:1", "status": "COMPLETE", "result": {"findings": []}},
            ),
            SimpleNamespace(event_type="RUN_COMPLETED", from_stage="DOC_CLOSING", to_stage="COMPLETED", created_at=now - timedelta(minutes=3), evidence_references={}),
        ],
        "run-zero-no-verdict": [
            SimpleNamespace(
                event_type="STAGE_INVOCATION_STARTED",
                from_stage=None,
                to_stage="IMPLEMENTING",
                created_at=now - timedelta(minutes=9),
                evidence_references={"claim_key": "stage-invocation:run-zero-no-verdict:APPLY:1", "executor": "codex", "provider_id": "openai", "model_id": "gpt-5"},
            ),
            SimpleNamespace(event_type="RUN_COMPLETED", from_stage="PR1", to_stage="COMPLETED", created_at=now - timedelta(minutes=8), evidence_references={}),
        ],
        "run-failed-cost": [
            SimpleNamespace(
                event_type="STAGE_INVOCATION_STARTED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=10),
                evidence_references={"claim_key": "stage-invocation:run-failed-cost:VERIFY:1", "executor": "opencode", "provider_id": "deepseek", "model_id": "deepseek-chat"},
            ),
            SimpleNamespace(
                event_type="STAGE_INVOCATION_FAILED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=5),
                evidence_references={"claim_key": "stage-invocation:run-failed-cost:VERIFY:1", "status": "FAILED", "result": {"findings": ["Assertion failed"]}},
            ),
        ],
        "run-unsettled": [
            SimpleNamespace(
                event_type="STAGE_INVOCATION_STARTED",
                from_stage=None,
                to_stage="VERIFYING",
                created_at=now - timedelta(minutes=12),
                evidence_references={"claim_key": "stage-invocation:run-unsettled:VERIFY:1", "executor": "codex", "provider_id": "openai", "model_id": "gpt-5"},
            ),
            SimpleNamespace(event_type="RUN_COMPLETED", from_stage="DOC_CLOSING", to_stage="COMPLETED", created_at=now - timedelta(minutes=4), evidence_references={}),
        ],
    }

    ledger_by_project = {
        "proj-a": [
            # Retry + main settlement for run-cfg-a (plus duplicate usage_identity that must be deduped)
            SimpleNamespace(id="l1", project_id="proj-a", job_id="job-1", change_id="chg-1", reservation_id="res-1", usage_identity="u-1", entry_type="SETTLEMENT", provider="openai", canonical_model_identity="gpt-5", amount_usd=Decimal("0.40")),
            SimpleNamespace(id="l1-dup", project_id="proj-a", job_id="job-1", change_id="chg-1", reservation_id="res-1", usage_identity="u-1", entry_type="SETTLEMENT", provider="openai", canonical_model_identity="gpt-5", amount_usd=Decimal("0.40")),
            SimpleNamespace(id="l2", project_id="proj-a", job_id="job-1", change_id="chg-1", reservation_id="res-1", usage_identity="u-2", entry_type="SETTLEMENT", provider="openai", canonical_model_identity="gpt-5", amount_usd=Decimal("0.25")),
            # run-cfg-b
            SimpleNamespace(id="l3", project_id="proj-a", job_id="job-2", change_id="chg-2", reservation_id="res-2", usage_identity="u-3", entry_type="SETTLEMENT", provider="google", canonical_model_identity="gemini-pro", amount_usd=Decimal("0.90")),
            # run-mixed
            SimpleNamespace(id="l4", project_id="proj-a", job_id="job-3", change_id="chg-3", reservation_id="res-3", usage_identity="u-4", entry_type="SETTLEMENT", provider="openrouter", canonical_model_identity="claude-sonnet", amount_usd=Decimal("0.55")),
        ],
        "proj-b": [
            # Verified USD 0 settlement for run-zero-no-verdict
            SimpleNamespace(id="l5", project_id="proj-b", job_id="job-4", change_id="chg-4", reservation_id="res-4", usage_identity="u-5", entry_type="SETTLEMENT", provider="openai", canonical_model_identity="gpt-5", amount_usd=Decimal("0.00")),
            # Failed run with settled cost
            SimpleNamespace(id="l6", project_id="proj-b", job_id="job-5", change_id="chg-5", reservation_id="res-5", usage_identity="u-6", entry_type="BREACH_SETTLEMENT", provider="deepseek", canonical_model_identity="deepseek-chat", amount_usd=Decimal("0.18")),
        ],
    }

    reservations_by_project = {
        "proj-a": [
            SimpleNamespace(reservation_id="res-1", run_id="run-cfg-a"),
            SimpleNamespace(reservation_id="res-2", run_id="run-cfg-b"),
            SimpleNamespace(reservation_id="res-3", run_id="run-mixed"),
        ],
        "proj-b": [
            SimpleNamespace(reservation_id="res-4", run_id="run-zero-no-verdict"),
            SimpleNamespace(reservation_id="res-5", run_id="run-failed-cost"),
        ],
    }

    event_repo = _BatchEventRepo(events_by_run)
    uow = SimpleNamespace(
        projects=_ListRepo(projects),
        orchestration_runs=_ListRepo(runs),
        jobs=_ScopedRepo({}),
        budget_ledger=_ScopedRepo(ledger_by_project),
        budget_reservations=_ScopedRepo(reservations_by_project),
        orchestration_stage_events=event_repo,
        operator_actions=_BatchEventRepo({}),
    )
    return uow, event_repo


def test_configuration_comparison_cohort_mixed_and_verdicts():
    now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
    uow, event_repo = _make_uow(now)

    # Exploratory view (no cohort selected): all 5 plottable runs visible, ranking disabled
    exploratory = ConfigurationComparisonService(uow).project(window_days=30)
    assert event_repo.list_by_runs_calls == 1
    assert event_repo.list_by_run_calls == 0
    assert exploratory.ranking_allowed is False
    assert exploratory.ranking_disabled_reason is not None
    assert len(exploratory.points) == 5
    assert len(exploratory.unplotted) == 1
    assert exploratory.unplotted[0].run_id == "run-unsettled"
    assert exploratory.unplotted[0].reason_code == "missing_cost"

    points_by_id = {p.run_id: p for p in exploratory.points}
    assert points_by_id["run-cfg-a"].verdict == "approved_first_pass"
    assert points_by_id["run-cfg-a"].cost_usd_text == "0.65"
    assert points_by_id["run-cfg-a"].duration_minutes == 15.0
    assert points_by_id["run-cfg-a"].evidence_url == "https://github.com/o/r/pull/1"

    assert points_by_id["run-cfg-b"].verdict == "approved_after_rework"
    assert points_by_id["run-cfg-b"].duration_minutes == 20.0

    assert points_by_id["run-mixed"].is_mixed is True
    assert points_by_id["run-mixed"].config_key == "mixed"
    assert points_by_id["run-mixed"].config_label == "Configuración mixta"
    assert len(points_by_id["run-mixed"].constituent_configs) == 2

    assert points_by_id["run-zero-no-verdict"].verdict == "no_verdict"
    assert points_by_id["run-zero-no-verdict"].cost_usd == 0.0
    assert points_by_id["run-zero-no-verdict"].cost_usd_text == "0"

    assert points_by_id["run-failed-cost"].run_status == "FAILED"
    assert points_by_id["run-failed-cost"].verdict == "rejected"
    assert points_by_id["run-failed-cost"].cost_usd_text == "0.18"

    # Cohort comparison view: bench-1 has 2 comparable single-model configs + 1 mixed + 1 unsettled
    cohort_view = ConfigurationComparisonService(uow).project(
        window_days=30, cohort_id="benchmark:bench-1"
    )
    assert cohort_view.ranking_allowed is True
    assert cohort_view.ranking_disabled_reason is None
    assert len(cohort_view.points) == 3
    assert len(cohort_view.unplotted) == 1
    groups_by_key = {g.config_key: g for g in cohort_view.groups}
    assert groups_by_key["mixed"].plotted_count == 1
    assert groups_by_key["codex|openai|gpt-5"].total_runs == 2
    assert groups_by_key["codex|openai|gpt-5"].plotted_count == 1
    assert groups_by_key["codex|openai|gpt-5"].coverage_pct == 50.0
