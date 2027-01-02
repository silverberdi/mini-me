from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

import minime.config as config_module
import minime.services.agent_runner as agent_runner_module
from minime.domain.models import JobLog
from minime.services import watchdog_service
from minime.services.watchdog_repository import PostgresWatchdogRepository
from minime.services.watchdog_service import WatchdogObservationService


def _run(*, updated_at):
    return SimpleNamespace(
        run_id="run-1",
        project_id="boxio",
        change_name="change-1",
        current_stage="APPLY",
        current_generation=2,
        current_candidate_sha="a" * 40,
        is_active=True,
        human_gate=None,
        stop_details={},
        updated_at=updated_at,
        active_job_id="job-1",
    )


def _event(event_type, evidence, created_at, *, from_stage="APPLY"):
    return SimpleNamespace(
        event_type=event_type,
        evidence_references=evidence,
        created_at=created_at,
        from_stage=from_stage,
    )


def test_recent_durable_activity_does_not_create_watchdog_observation():
    now = datetime.now(UTC)
    events = [_event("STAGE_INVOCATION_STARTED", {}, now - timedelta(seconds=20))]

    result = WatchdogObservationService().observe(
        _run(updated_at=now), events, threshold_minutes=15, now=now
    )

    assert result is None


def test_recent_persisted_job_log_is_watchdog_activity():
    now = datetime.now(UTC)
    log = JobLog(
        job_id="job-1",
        stream="stdout",
        message="native output",
        timestamp=now - timedelta(seconds=20),
    )

    result = WatchdogObservationService().observe(
        _run(updated_at=now - timedelta(minutes=30)),
        [],
        job_logs=[log],
        threshold_minutes=15,
        now=now,
    )

    assert result is None


def test_missing_watchdog_settings_use_three_minute_fallback():
    repository = PostgresWatchdogRepository(SimpleNamespace(get=lambda _model, _key: None))

    assert repository.get_settings()["inactivity_threshold_minutes"] == 3


def test_recent_run_update_prevents_stale_prior_stage_events_from_marking_stall():
    now = datetime.now(UTC)
    old = now - timedelta(minutes=30)
    events = [_event("STAGE_INVOCATION_STARTED", {}, old)]

    result = WatchdogObservationService().observe(
        _run(updated_at=now), events, threshold_minutes=15, now=now
    )

    assert result is None


def test_current_stage_stale_events_ignore_paused_run_updated_at_heartbeat():
    now = datetime.now(UTC)
    old = now - timedelta(minutes=30)
    events = [_event("STAGE_INVOCATION_FAILED", {"attempt_id": "a2"}, old)]

    result = WatchdogObservationService().observe(
        _run(updated_at=now),
        events,
        threshold_minutes=15,
        now=now,
    )

    assert result is not None
    assert result["status"] == "OBSERVED"
    assert result["root_cause"] == "no_recent_activity"


def test_ambiguous_invocations_wait_for_inactivity_threshold():
    now = datetime.now(UTC)
    started = now - timedelta(seconds=10)
    events = [
        _event("STAGE_INVOCATION_STARTED", {"attempt_id": "a1"}, started),
        _event("STAGE_INVOCATION_STARTED", {"attempt_id": "a2"}, started),
    ]

    result = WatchdogObservationService().observe(
        _run(updated_at=started), events, threshold_minutes=15, now=now
    )

    assert result is None


def test_stale_run_produces_candidate_bound_read_only_observation():
    now = datetime.now(UTC)
    old = now - timedelta(minutes=20)
    events = [_event("STAGE_INVOCATION_STARTED", {"candidate": {"stage": "APPLY"}}, old)]

    result = WatchdogObservationService().observe(
        _run(updated_at=old), events, threshold_minutes=15, now=now
    )

    assert result is not None
    assert result["status"] == "OBSERVED"
    assert result["root_cause"] == "no_recent_activity"
    assert result["candidate_sha"] == "a" * 40
    assert result["candidate_generation"] == 2
    assert result["action"] is None
    assert result["action_result"] == {"status": "NOT_ATTEMPTED"}
    assert result["evidence"]["event_identity"]


def test_recurrence_matches_the_persisted_transition_key():
    diagnosis = {
        "project_id": "project",
        "run_id": "current",
        "root_cause": "no_recent_activity",
        "affected_component": "apply",
        "evidence": {"sre_intervention_transition_key": "watchdog:repeatable"},
    }
    prior = {
        **diagnosis,
        "run_id": "previous",
        "evidence": {
            "sre_intervention_transition_key": "watchdog:repeatable",
            "event_identity": "previous-event",
        },
    }
    repo = SimpleNamespace(list_diagnoses=lambda **_kwargs: [prior])

    assert WatchdogObservationService.has_prior_sre_pattern(repo, diagnosis) is True


def test_event_deduplication_does_not_hide_distinct_events_in_same_run_slot():
    diagnosis = {
        "project_id": "project",
        "run_id": "run-1",
        "stage": "APPLY",
        "candidate_generation": 1,
        "evidence": {"event_identity": "event-2"},
    }
    prior = {
        "project_id": "project",
        "run_id": "run-1",
        "stage": "APPLY",
        "candidate_generation": 1,
        "evidence": {"event_identity": "event-1"},
    }
    repo = SimpleNamespace(
        list_diagnoses=lambda **_kwargs: [prior],
        get_by_event_identity=lambda identity: next(
            (item for item in [prior] if item["evidence"]["event_identity"] == identity),
            None,
        ),
    )

    assert WatchdogObservationService.has_persisted_event(repo, diagnosis) is False
    assert (
        WatchdogObservationService.has_persisted_event(
            repo, {**diagnosis, "evidence": {"event_identity": "event-1"}}
        )
        is True
    )


def test_proven_absent_child_is_detected_before_threshold(monkeypatch):
    now = datetime.now(UTC)
    start = now - timedelta(seconds=5)
    events = [
        _event(
            "STAGE_INVOCATION_STARTED",
            {"attempt_id": "a1", "started_at": start.isoformat(), "candidate": {"stage": "APPLY"}},
            start,
        ),
        _event(
            "STAGE_INVOCATION_PROCESS_STARTED",
            {"attempt_id": "a1", "process_identity": {"pid": 123}},
            start,
        ),
    ]
    monkeypatch.setattr(watchdog_service, "process_identity_state", lambda _: "GONE")

    result = WatchdogObservationService().observe(
        _run(updated_at=start), events, threshold_minutes=15, now=now
    )

    assert result is not None
    assert result["root_cause"] == "orphaned_stage_process"
    assert result["evidence"]["process_absence_proven"] is True


@pytest.mark.parametrize("state", ["ALIVE", "UNKNOWN"])
def test_pending_normalization_does_not_emit_stall_before_absence_is_proven(monkeypatch, state):
    now = datetime.now(UTC)
    start = now - timedelta(minutes=30)
    events = [
        _event(
            "STAGE_INVOCATION_STARTED",
            {"attempt_id": "normalization-1", "candidate": {"stage": "PREPARING_EXECUTION"}},
            start,
            from_stage="PREPARING_EXECUTION",
        ),
        _event(
            "STAGE_INVOCATION_PROCESS_STARTED",
            {"attempt_id": "normalization-1", "process_identity": {"pid": 123}},
            start,
            from_stage="PREPARING_EXECUTION",
        ),
    ]
    monkeypatch.setattr(watchdog_service, "process_identity_state", lambda _: state)
    run = _run(updated_at=start)
    run.current_stage = "PREPARING_EXECUTION"

    assert WatchdogObservationService().observe(run, events, threshold_minutes=15, now=now) is None


def test_human_gate_is_not_reclassified_as_watchdog_stall():
    now = datetime.now(UTC)
    run = _run(updated_at=now - timedelta(hours=1))
    run.human_gate = "NEEDS_HUMAN"

    assert WatchdogObservationService().observe(run, [], now=now) is None


def test_forced_diagnosis_bypasses_threshold_without_fabricating_a_stall():
    now = datetime.now(UTC)
    result = WatchdogObservationService().observe(
        _run(updated_at=now), [], threshold_minutes=15, force=True, now=now
    )

    assert result is not None
    assert result["status"] == "CURRENT"
    assert result["root_cause"] == "no_stall_observed"
    assert result["action_result"] == {"status": "NOT_ATTEMPTED"}


def test_forced_diagnosis_inspects_paused_recovery_hold():
    now = datetime.now(UTC)
    run = _run(updated_at=now)
    run.stop_details = {"recovery_hold": {"stage": "apply", "reason": "dead_process"}}

    result = WatchdogObservationService().observe(run, [], force=True, now=now)

    assert result is not None
    assert result["status"] == "OBSERVED"
    assert result["root_cause"] == "recovery_hold"
    assert result["evidence"]["recovery_hold"]["reason"] == "dead_process"


def test_review_rejection_is_not_mechanically_recoverable():
    now = datetime.now(UTC)
    run = _run(updated_at=now - timedelta(minutes=20))
    run.current_stage = "CODE_REVIEW"
    run.stop_details = {"code_review": {"verdict": "REJECTED"}}
    observation = WatchdogObservationService().observe(run, [], force=True, now=now)
    assert observation is not None
    observation["status"] = "OBSERVED"

    eligible, reason = WatchdogObservationService.mechanical_recovery_eligibility(run, observation)

    assert eligible is False
    assert "rechazó" in reason


def test_only_proposal_feasibility_gate_gets_sre_diagnostic_context():
    run = _run(updated_at=datetime.now(UTC))
    run.human_gate = "NEEDS_HUMAN"
    run.stop_details = {}
    gate = {
        "gate": "proposal_feasibility",
        "gate_id": "gate-1",
        "question": "Original question",
        "options": ["Option A", "Option B"],
        "blockers": ["fallback warning"],
        "task_feasibility": [{"task_id": "1.1"}],
    }

    observation = WatchdogObservationService().observe_human_gate(run, gate)
    assert observation is not None
    assert observation["trigger"] == "proposal_feasibility_human_gate"
    assert observation["evidence"]["question"] == "Original question"
    assert observation["evidence"]["options"] == ["Option A", "Option B"]
    assert (
        WatchdogObservationService().observe_human_gate(run, {**gate, "gate": "business_decision"})
        is None
    )


def test_intervention_event_write_is_idempotent():
    from tests.conftest import InMemoryPersistenceUnitOfWork

    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun

    uow = InMemoryPersistenceUnitOfWork()
    run = OrchestrationRun(
        project_id="project",
        change_name="change",
        base_sha="main",
        current_stage=OrchestrationStage.IMPLEMENTING,
        current_candidate_sha="a" * 40,
    )
    assert (
        WatchdogObservationService.record_intervention_event(
            uow,
            run,
            event_type="SRE_UNBLOCKER_ATTEMPTED",
            transition_key="sre-unblocker:test-attempt",
            evidence={"trigger": "test", "secret": "refresh_token=private"},
        )
        is True
    )
    assert (
        WatchdogObservationService.record_intervention_event(
            uow,
            run,
            event_type="SRE_UNBLOCKER_ATTEMPTED",
            transition_key="sre-unblocker:test-attempt",
            evidence={"trigger": "test"},
        )
        is False
    )
    events = uow.orchestration_stage_events.list_by_run(run.run_id)
    assert len(events) == 1
    assert events[0].actor == "sre_unblocker"
    assert "private" not in str(events[0].evidence_references)


def test_improvement_feed_requires_prior_run_with_linked_intervention():
    diagnosis = {
        "project_id": "project",
        "run_id": "current",
        "root_cause": "no_recent_activity",
        "affected_component": "apply",
    }
    history = [
        {**diagnosis, "run_id": "old-unlinked", "evidence": {}},
        {
            **diagnosis,
            "run_id": "old-linked",
            "evidence": {
                "sre_intervention_transition_key": "sre-unblocker:attempt:123",
            },
        },
    ]
    repo = SimpleNamespace(list_diagnoses=lambda **_kwargs: history)
    assert WatchdogObservationService.has_prior_sre_pattern(repo, diagnosis) is True
    assert (
        WatchdogObservationService.has_prior_sre_pattern(
            SimpleNamespace(list_diagnoses=lambda **_kwargs: history[:1]), diagnosis
        )
        is False
    )


def test_watchdog_suggestion_payload_exposes_source_intervention_event():
    from minime.services.watchdog_repository import PostgresWatchdogRepository

    row = SimpleNamespace(
        id="diagnosis-1",
        project_id="project",
        run_id="run-1",
        change_name="change",
        stage="APPLY",
        candidate_sha="a" * 40,
        candidate_generation=1,
        status="OBSERVED",
        root_cause="no_recent_activity",
        affected_component="apply",
        summary="Observed stall",
        evidence={
            "sre_intervention_transition_key": "sre-unblocker:attempt:123",
        },
        action=None,
        action_result={},
        improvement_suggestion="Improve prevention",
        suggestion_status="pending",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    payload = PostgresWatchdogRepository._diagnosis_payload(row)
    assert payload["source_intervention_transition_key"] == "sre-unblocker:attempt:123"


@pytest.mark.asyncio
async def test_unavailable_semantic_model_is_recorded_without_changing_observed_playbook(
    tmp_path, monkeypatch
):
    from minime.config import CliInvocationProfile

    observation = {
        "project_id": "boxio",
        "run_id": "run-1",
        "change_name": "change-1",
        "stage": "APPLY",
        "candidate_sha": "a" * 40,
        "root_cause": "orphaned_stage_process",
        "evidence": {"process_absence_proven": True},
        "action": None,
        "action_result": {"status": "NOT_ATTEMPTED"},
    }
    monkeypatch.setattr(config_module, "load_config", lambda: SimpleNamespace())
    monkeypatch.setattr(
        config_module,
        "resolve_cli_invocation",
        lambda *_args, **_kwargs: CliInvocationProfile(
            provider="codex",
            role="thinking",
            executable="codex",
            args=("exec", "-"),
            prompt_transport="stdin",
        ),
    )

    class UnavailableRunner:
        def __init__(self, **_kwargs):
            pass

        async def run(self, **_kwargs):
            assert "minime-sre-unblocker" in _kwargs["prompt_context"]
            assert "Original OpenSpec question" in _kwargs["prompt_context"]
            assert '"Original option A"' in _kwargs["prompt_context"]
            return SimpleNamespace(
                exit_code=1,
                final_response_status="FAILED",
                final_response=None,
            )

    monkeypatch.setattr(agent_runner_module, "CliAgentRunner", UnavailableRunner)
    result = await WatchdogObservationService().add_semantic_diagnosis(
        observation,
        {"provider_id": "provider", "harness_id": "codex", "canonical_model_id": "model"},
        worktree_path=tmp_path,
        human_payload={
            "question": "Original OpenSpec question",
            "options": ["Original option A", "Original option B"],
        },
    )

    assert result["evidence"]["semantic_model_status"] == "UNAVAILABLE"
    assert result["evidence"]["semantic_model_provider_id"] == "provider"
    assert result["evidence"]["semantic_model_harness_id"] == "codex"
    assert result["evidence"]["semantic_model_id"] == "model"
    assert result["action_result"] == {"status": "NOT_ATTEMPTED"}
    assert result["candidate_sha"] == "a" * 40


def test_create_mechanical_recovery_action_autonomous_success():
    from minime.domain.enums import OperatorActionStatus, OperatorActionType

    run = _run(updated_at=datetime.now(UTC))
    run.active_job_id = "job-1"
    observation = {
        "id": "diag-1",
        "event_identity": "evt-id-123",
        "stage": "APPLY",
        "status": "OBSERVED",
        "root_cause": "no_recent_activity",
    }
    saved_actions = []
    saved_diagnoses = []

    class MockActionRepo:
        def get_by_request_id(self, req_id):
            return None

        def list_by_run(self, run_id, limit=100):
            return saved_actions

        def save(self, action):
            saved_actions.append(action)

    class MockWatchdogRepo:
        def save_diagnosis(self, diag):
            saved_diagnoses.append(diag)

    uow = SimpleNamespace(
        operator_actions=MockActionRepo(),
        watchdog=MockWatchdogRepo(),
        orchestration_runs=SimpleNamespace(save=lambda r: None),
        commit=lambda: None,
    )

    service = WatchdogObservationService()
    action, reason = service.create_mechanical_recovery_action(
        uow, run, observation, actor_identity="system:watchdog_autonomous"
    )

    assert action is not None
    assert reason is None
    assert action.actor_identity == "system:watchdog_autonomous"
    assert action.status == OperatorActionStatus.ACCEPTED
    assert action.action_type == OperatorActionType.RETRY
    assert action.summary == "Autonomous Watchdog accepted one mechanical retry."
    assert observation["action"] == "RETRY"
    assert observation["action_result"] == {"status": "QUEUED"}
    assert len(saved_actions) == 1
    assert len(saved_diagnoses) == 1


def test_create_mechanical_recovery_action_attempt_bounds_exhaustion():
    from minime.domain.enums import OperatorActionType

    run = _run(updated_at=datetime.now(UTC))
    run.active_job_id = "job-1"
    observation = {
        "id": "diag-2",
        "event_identity": "evt-id-456",
        "stage": "APPLY",
        "status": "OBSERVED",
        "root_cause": "orphaned_stage_process",
    }
    # Simulate 3 prior retries for the apply stage
    prior_actions = [
        SimpleNamespace(
            action_type=OperatorActionType.RETRY,
            parameters_json={"stage": "apply", "diagnosis_identity": f"prior-{i}"},
        )
        for i in range(3)
    ]
    saved_diagnoses = []

    class MockActionRepo:
        def get_by_request_id(self, req_id):
            return None

        def list_by_run(self, run_id, limit=100):
            return prior_actions

        def save(self, action):
            pass

    class MockWatchdogRepo:
        def save_diagnosis(self, diag):
            saved_diagnoses.append(diag)

    uow = SimpleNamespace(
        operator_actions=MockActionRepo(),
        watchdog=MockWatchdogRepo(),
        orchestration_runs=SimpleNamespace(save=lambda r: None),
        commit=lambda: None,
    )

    service = WatchdogObservationService()
    action, reason = service.create_mechanical_recovery_action(
        uow, run, observation, actor_identity="system:watchdog_autonomous"
    )

    assert action is None
    assert "límite de reintentos mecánicos (3) fue alcanzado" in reason
    assert run.stop_details.get("recovery_exhausted") is True
    assert run.stop_details.get("retry_exhausted") is True
    assert observation["status"] == "HUMAN_REQUIRED"
    assert observation["action_result"]["status"] == "EXHAUSTED"


@pytest.mark.asyncio
async def test_add_semantic_diagnosis_parses_structural_rca_for_mejora_continua(
    monkeypatch, tmp_path
):
    import minime.config as config_module
    import minime.services.agent_runner as agent_runner_module
    from minime.config import CliInvocationProfile

    run = _run(updated_at=datetime.now(UTC) - timedelta(minutes=6))
    observation = WatchdogObservationService().observe(run, [], threshold_minutes=5)
    assert observation is not None

    monkeypatch.setattr(
        config_module,
        "resolve_cli_invocation",
        lambda *_args, **_kwargs: CliInvocationProfile(
            provider="codex",
            role="thinking",
            executable="codex",
            args=("exec", "-"),
            prompt_transport="stdin",
        ),
    )

    class StructuralRunner:
        def __init__(self, **_kwargs):
            pass

        async def run(self, **_kwargs):
            return SimpleNamespace(
                exit_code=0,
                final_response_status="COMPLETE",
                final_response=(
                    "```json\n"
                    '{"classification":"structural_improvement_required",'
                    '"playbook":"none",'
                    '"what_is_happening":"Falta utc_now en cli.main",'
                    '"why_it_is_happening":"No se importó utc_now desde minime.domain.models",'
                    '"optimal_solution":"Importar utc_now y cubrir con test de recuperación",'
                    '"recommended_action":"pause_and_record",'
                    '"human_notice":"Requiere ajuste en código; registrado en Mejora Continua.",'
                    '"suggested_options":[]}\n'
                    "```"
                ),
            )

    monkeypatch.setattr(agent_runner_module, "CliAgentRunner", StructuralRunner)
    result = await WatchdogObservationService().add_semantic_diagnosis(
        observation,
        {"provider_id": "provider", "harness_id": "codex", "canonical_model_id": "model"},
        worktree_path=tmp_path,
    )

    assert result["evidence"]["semantic_model_status"] == "COMPLETED"
    assert (
        result["evidence"]["semantic_structured"]["classification"]
        == "structural_improvement_required"
    )
    assert "Qué está pasando: Falta utc_now en cli.main" in result["improvement_suggestion"]
    assert "Por qué está pasando: No se importó utc_now" in result["improvement_suggestion"]
    assert "Solución óptima: Importar utc_now" in result["improvement_suggestion"]


def test_resolve_watchdog_worktree_path_and_structural_pause(tmp_path):
    from minime.cli.main import (
        _pause_run_for_structural_improvement,
        _resolve_watchdog_worktree_path,
    )
    from minime.domain.enums import HumanGate, OrchestrationStopOutcome

    wt_dir = tmp_path / "wt"
    wt_dir.mkdir()
    run = _run(updated_at=datetime.now(UTC))
    run.active_job_id = None

    uow = SimpleNamespace(
        orchestration_worktree_ownerships=SimpleNamespace(
            get_by_job_id=lambda _jid: None,
            list_by_project=lambda _pid: [
                SimpleNamespace(run_id=run.run_id, canonical_worktree_path=str(wt_dir))
            ],
        ),
        project_managed_repository_bindings=SimpleNamespace(get_by_project_id=lambda _pid: None),
        orchestration_runs=SimpleNamespace(save=lambda _r: None),
    )
    assert _resolve_watchdog_worktree_path(uow, run) == str(wt_dir)

    obs = {"id": "diag-struct-1", "improvement_suggestion": "RCA completo"}
    structured = {
        "classification": "structural_improvement_required",
        "what_is_happening": "Fallo estructural",
        "why_it_is_happening": "Causa raíz",
        "optimal_solution": "Fix en orquestador",
        "human_notice": "No resoluble en runtime; registrado en Mejora Continua.",
    }
    _pause_run_for_structural_improvement(uow, run, obs, structured)
    assert run.human_gate == HumanGate.NEEDS_HUMAN
    assert run.stop_outcome == OrchestrationStopOutcome.NEEDS_HUMAN
    assert run.stop_reason == "No resoluble en runtime; registrado en Mejora Continua."
    assert run.stop_details["structural_improvement_recorded"]["diagnosis_id"] == "diag-struct-1"
    assert run.stop_details["human_payload"]["gate"] == "structural_improvement_required"


def test_watchdog_observe_extracts_last_failure_error_from_stage_invocation_failed():
    run = _run(updated_at=datetime.now(UTC) - timedelta(minutes=6))
    events = [
        SimpleNamespace(
            event_type="STAGE_INVOCATION_FAILED",
            created_at=datetime.now(UTC) - timedelta(minutes=6),
            evidence_references={
                "result": {
                    "error": "Published-version evidence cannot complete candidate task(s) without an exact matching full SHA: 2.2",
                }
            },
        )
    ]

    observation = WatchdogObservationService().observe(run, events, threshold_minutes=5)
    assert observation is not None
    assert (
        observation["evidence"]["last_failure_error"]
        == "Published-version evidence cannot complete candidate task(s) without an exact matching full SHA: 2.2"
    )


def test_watchdog_mechanical_recovery_eligibility_respects_semantic_classification():
    service = WatchdogObservationService()
    run = _run(updated_at=datetime.now(UTC) - timedelta(minutes=6))
    for classification in ("human_decision_required", "structural_improvement_required"):
        eligible, reason = service.mechanical_recovery_eligibility(
            run,
            {
                "stage": "IMPLEMENTING",
                "status": "OBSERVED",
                "root_cause": "orphaned_stage_process",
                "evidence": {
                    "semantic_structured": {
                        "classification": classification,
                        "human_notice": f"Bloqueo {classification}",
                    }
                },
            },
        )
        assert eligible is False
        assert classification in (reason or "")


def test_partial_implementing_orphan_opens_gate_before_semantic_diagnosis(
    tmp_path, monkeypatch
):
    import subprocess
    from tests.conftest import InMemoryPersistenceUnitOfWork
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun, OrchestrationStageEvent
    from minime.services.watchdog_service import (
        PARTIAL_IMPLEMENTING_RECOVERY_GATE,
        RESUME_PARTIAL_IMPLEMENTATION,
        WatchdogObservationService,
    )

    worktree = tmp_path / "worktree"
    worktree.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=worktree, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=worktree, check=True)
    source = worktree / "module.py"
    source.write_text("value = 'base'\n")
    subprocess.run(["git", "add", "module.py"], cwd=worktree, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=worktree, check=True, capture_output=True)
    candidate_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=worktree, text=True
    ).strip()
    source.write_text("value = 'partial work'\n")
    (worktree / "scratch.txt").write_text("untracked partial work\n")

    uow = InMemoryPersistenceUnitOfWork()
    run = OrchestrationRun(
        run_id="partial-implementing-run",
        project_id="partial-implementing-project",
        change_name="issue-674",
        base_sha=candidate_sha,
        current_stage=OrchestrationStage.IMPLEMENTING,
        current_generation=1,
    )
    uow.orchestration_runs.save(run)
    attempt_id = "orphaned-implementing-attempt"
    candidate = {
        "run_id": run.run_id,
        "stage": "APPLY",
        "worktree": str(worktree.resolve()),
        "branch": "main",
        "generation": 1,
        "candidate_sha": candidate_sha,
        "candidate_fingerprint": "entry-fingerprint",
        "fingerprint": "entry-identity",
    }
    claim_key = f"stage-invocation:{run.run_id}:APPLY:entry-identity"
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_STARTED",
        evidence_references={
            "attempt_id": attempt_id,
            "claim_key": claim_key,
            "candidate": candidate,
            "recovery_count": 0,
            "coordinator_process": {"status": "AVAILABLE", "host": "host", "boot_id": "boot", "pid": 100, "start_marker": "one"},
        },
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_PROCESS_STARTED",
        evidence_references={
            "attempt_id": attempt_id,
            "process_identity": {"status": "AVAILABLE", "host": "host", "boot_id": "boot", "pid": 101, "start_marker": "two"},
        },
    ))
    monkeypatch.setattr(watchdog_service, "process_identity_state", lambda _identity: "GONE")

    observation = {
        "run_id": run.run_id,
        "stage": "IMPLEMENTING",
        "status": "OBSERVED",
        "root_cause": "orphaned_stage_process",
        "attempt_id": attempt_id,
        "event_identity": "orphan-event-1",
        "evidence": {"process_absence_proven": True, "attempt_id": attempt_id},
    }
    original_tracked = source.read_text()
    original_untracked = (worktree / "scratch.txt").read_text()
    gate = WatchdogObservationService().prepare_partial_implementation_gate(
        uow, run, observation, worktree_path=worktree
    )

    assert gate is not None
    assert gate["gate"] == PARTIAL_IMPLEMENTING_RECOVERY_GATE
    assert [option["response_text"] for option in gate["options"]] == [
        RESUME_PARTIAL_IMPLEMENTATION,
        "CONSERVAR_WORKTREE_Y_MANTENER_RUN_DETENIDO",
    ]
    assert run.human_gate.value == "NEEDS_HUMAN"
    assert observation["status"] == "HUMAN_REQUIRED"
    assert source.read_text() == original_tracked
    assert (worktree / "scratch.txt").read_text() == original_untracked
    events = uow.orchestration_stage_events.list_by_run(run.run_id)
    assert "WATCHDOG_PARTIAL_IMPLEMENTING_GATE_REQUIRED" in [event.event_type for event in events]
    event_count = len(events)
    duplicate_gate = WatchdogObservationService().prepare_partial_implementation_gate(
        uow, run, observation, worktree_path=worktree
    )
    assert duplicate_gate is None
    assert len(uow.orchestration_stage_events.list_by_run(run.run_id)) == event_count


def test_partial_implementing_orphan_with_ambiguous_identity_has_hold_only_gate(
    tmp_path, monkeypatch
):
    import subprocess
    from tests.conftest import InMemoryPersistenceUnitOfWork
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun, OrchestrationStageEvent
    from minime.services.watchdog_service import (
        HOLD_PARTIAL_IMPLEMENTATION,
        WatchdogObservationService,
    )

    worktree = tmp_path / "worktree"
    worktree.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=worktree, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=worktree, check=True)
    (worktree / "module.py").write_text("value = 'base'\n")
    subprocess.run(["git", "add", "module.py"], cwd=worktree, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=worktree, check=True, capture_output=True)
    candidate_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=worktree, text=True
    ).strip()
    (worktree / "module.py").write_text("value = 'partial'\n")

    uow = InMemoryPersistenceUnitOfWork()
    run = OrchestrationRun(
        run_id="ambiguous-partial-run", project_id="project", change_name="issue-674",
        base_sha=candidate_sha, current_stage=OrchestrationStage.IMPLEMENTING,
        current_generation=1,
    )
    uow.orchestration_runs.save(run)
    attempt_id = "ambiguous-attempt"
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_STARTED",
        evidence_references={
            "attempt_id": attempt_id,
            "claim_key": f"stage-invocation:{run.run_id}:APPLY:wrong",
            "candidate": {
                "run_id": run.run_id, "stage": "APPLY", "worktree": "/wrong/worktree",
                "branch": "main", "generation": 1, "candidate_sha": candidate_sha,
            },
        },
    ))
    monkeypatch.setattr(watchdog_service, "process_identity_state", lambda _identity: "GONE")
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_PROCESS_STARTED",
        evidence_references={
            "attempt_id": attempt_id,
            "process_identity": {"status": "AVAILABLE", "host": "host", "boot_id": "boot", "pid": 101, "start_marker": "two"},
        },
    ))
    observation = {
        "run_id": run.run_id, "stage": "IMPLEMENTING", "status": "OBSERVED",
        "root_cause": "orphaned_stage_process", "attempt_id": attempt_id,
        "event_identity": "ambiguous-orphan",
        "evidence": {"process_absence_proven": True, "attempt_id": attempt_id},
    }
    gate = WatchdogObservationService().prepare_partial_implementation_gate(
        uow, run, observation, worktree_path=worktree
    )
    assert gate is not None
    assert [option["response_text"] for option in gate["options"]] == [HOLD_PARTIAL_IMPLEMENTATION]


@pytest.mark.parametrize("ambiguous_identity", [False, True])
def test_clean_implementing_orphan_requires_proven_candidate_identity(
    tmp_path, monkeypatch, ambiguous_identity
):
    import subprocess
    from tests.conftest import InMemoryPersistenceUnitOfWork
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun, OrchestrationStageEvent
    from minime.services.watchdog_service import WatchdogObservationService
    import minime.services.watchdog_service as watchdog_module

    worktree = tmp_path / "clean-worktree"
    worktree.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=worktree, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=worktree, check=True)
    source = worktree / "module.py"
    source.write_text("value = 'base'\n")
    subprocess.run(["git", "add", "module.py"], cwd=worktree, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=worktree, check=True, capture_output=True)
    candidate_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=worktree, text=True
    ).strip()
    run = OrchestrationRun(
        run_id="clean-partial-run", project_id="clean-partial-project",
        change_name="issue-674", base_sha=candidate_sha,
        current_stage=OrchestrationStage.IMPLEMENTING, current_generation=1,
    )
    uow = InMemoryPersistenceUnitOfWork()
    uow.orchestration_runs.save(run)
    attempt_id = "clean-orphan-attempt"
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_STARTED",
        evidence_references={
            "attempt_id": attempt_id,
            "candidate": {
                "run_id": run.run_id, "stage": "APPLY",
                "worktree": "/wrong/worktree" if ambiguous_identity else str(worktree.resolve()),
                "branch": "main",
                "generation": 1, "candidate_sha": candidate_sha,
            },
        },
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run.run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_PROCESS_STARTED",
        evidence_references={
            "attempt_id": attempt_id,
            "process_identity": {
                "status": "AVAILABLE", "host": "host", "boot_id": "boot",
                "pid": 100, "start_marker": "orphaned",
            },
        },
    ))
    monkeypatch.setattr(watchdog_module, "process_identity_state", lambda _identity: "GONE")
    observation = {
        "run_id": run.run_id, "stage": "IMPLEMENTING", "status": "OBSERVED",
        "root_cause": "orphaned_stage_process", "attempt_id": attempt_id,
        "evidence": {"process_absence_proven": True, "attempt_id": attempt_id},
    }
    event_count = len(uow.orchestration_stage_events.list_by_run(run.run_id))

    gate = WatchdogObservationService().prepare_partial_implementation_gate(
        uow, run, observation, worktree_path=worktree
    )

    if ambiguous_identity:
        from minime.services.watchdog_service import HOLD_PARTIAL_IMPLEMENTATION

        assert gate is not None
        assert [item["response_text"] for item in gate["options"]] == [HOLD_PARTIAL_IMPLEMENTATION]
        assert run.human_gate.value == "NEEDS_HUMAN"
    else:
        assert gate is None
        assert run.human_gate is None
        assert len(uow.orchestration_stage_events.list_by_run(run.run_id)) == event_count
    assert source.read_text() == "value = 'base'\n"


@pytest.mark.asyncio
async def test_watchdog_add_semantic_diagnosis_resolves_provider_role_dynamically(
    monkeypatch, tmp_path
):
    from minime import config as config_module
    from minime.config import CliInvocationProfile
    from minime.services import agent_runner as agent_runner_module

    run = _run(updated_at=datetime.now(UTC) - timedelta(minutes=6))
    observation = WatchdogObservationService().observe(run, [], threshold_minutes=5)
    assert observation is not None

    monkeypatch.setattr(
        config_module,
        "load_config",
        lambda: SimpleNamespace(
            providers={
                "custom-provider": SimpleNamespace(roles=("execution",)),
            }
        ),
    )

    captured: dict[str, str] = {}

    def fake_resolve(provider, role, **_kwargs):
        captured["provider"] = provider
        captured["role"] = role
        return CliInvocationProfile(
            provider=provider,
            role=role,
            executable="custom-cli",
            args=("run",),
            prompt_transport="stdin",
        )

    monkeypatch.setattr(config_module, "resolve_cli_invocation", fake_resolve)

    class CustomRunner:
        def __init__(self, **_kwargs):
            pass

        async def run(self, **_kwargs):
            return SimpleNamespace(
                exit_code=0,
                final_response_status="COMPLETE",
                final_response=(
                    '{"classification":"human_decision_required",'
                    '"playbook":"none",'
                    '"what_is_happening":"Tag inválido en tasks.md",'
                    '"why_it_is_happening":"Propose usó PUBLISHED_EVIDENCE para un asset externo",'
                    '"optimal_solution":"Reescribir tasks.md 2.2 sin tag reservado",'
                    '"recommended_action":"pause_and_record",'
                    '"human_notice":"Requiere corrección en tasks.md.",'
                    '"suggested_options":[]}'
                ),
            )

    monkeypatch.setattr(agent_runner_module, "CliAgentRunner", CustomRunner)
    result = await WatchdogObservationService().add_semantic_diagnosis(
        observation,
        {"provider_id": "provider", "harness_id": "custom-provider", "canonical_model_id": "model"},
        worktree_path=tmp_path,
    )

    assert captured == {"provider": "custom-provider", "role": "execution"}
    assert result["evidence"]["semantic_model_status"] == "COMPLETED"
    assert result["evidence"]["semantic_structured"]["classification"] == "human_decision_required"


def test_observe_skips_pr_pending_when_ci_checks_in_progress_or_below_external_floor():
    now = datetime.now(UTC)
    run_ci = SimpleNamespace(
        run_id="run-pr1-ci",
        project_id="mini-me",
        change_name="req-631-test",
        current_stage="PR1_PENDING",
        is_active=True,
        human_gate=None,
        updated_at=now - timedelta(minutes=4),
        stop_details={
            "required_project_ci_checks": {
                "Backend validation": {"status": "in_progress", "conclusion": None}
            }
        },
        candidate_sha="a" * 40,
        candidate_generation=1,
    )
    assert WatchdogObservationService().observe(run_ci, [], threshold_minutes=3, now=now) is None

    run_wait = SimpleNamespace(
        run_id="run-pr1-wait",
        project_id="mini-me",
        change_name="req-631-test",
        current_stage="PR1_PENDING",
        is_active=True,
        human_gate=None,
        updated_at=now - timedelta(minutes=4),
        stop_details={},
        candidate_sha="a" * 40,
        candidate_generation=1,
    )
    assert WatchdogObservationService().observe(run_wait, [], threshold_minutes=3, now=now) is None

    run_stalled = SimpleNamespace(
        run_id="run-pr1-stalled",
        project_id="mini-me",
        change_name="req-631-test",
        current_stage="PR1_PENDING",
        is_active=True,
        human_gate=None,
        updated_at=now - timedelta(minutes=11),
        stop_details={},
        candidate_sha="a" * 40,
        candidate_generation=1,
    )
    obs = WatchdogObservationService().observe(run_stalled, [], threshold_minutes=3, now=now)
    assert obs is not None
    assert obs["root_cause"] == "no_recent_activity"


def test_watchdog_ignores_prior_stage_failures_when_observing_pr1_pending():
    now = datetime.now(UTC)
    run = SimpleNamespace(
        run_id="run-pr1-prior-failure",
        project_id="mini-me",
        change_name="req-837-test",
        current_stage="PR1_PENDING",
        is_active=True,
        human_gate=None,
        updated_at=now - timedelta(minutes=11),
        stop_details={},
        candidate_sha="a" * 40,
        candidate_generation=1,
    )
    events = [
        SimpleNamespace(
            event_type="STAGE_INVOCATION_FAILED",
            to_stage="CODE_REVIEW",
            created_at=now - timedelta(minutes=25),
            evidence_references={
                "candidate": {"stage": "CODE_REVIEW"},
                "result": {"error": "PRIMARY_STAGE_BUDGET_GATE_UNAVAILABLE"},
            },
        ),
        SimpleNamespace(
            event_type="STAGE_INVOCATION_COMPLETED",
            to_stage="CODE_REVIEW",
            created_at=now - timedelta(minutes=15),
            evidence_references={"candidate": {"stage": "CODE_REVIEW"}},
        ),
        SimpleNamespace(
            event_type="DISPATCH_WAITING",
            to_stage="PR1_PENDING",
            created_at=now - timedelta(minutes=12),
            evidence_references={"stage": "PR1_PENDING"},
        ),
    ]
    obs = WatchdogObservationService().observe(run, events, threshold_minutes=5, now=now)
    assert obs is not None
    assert "last_failure_error" not in obs["evidence"]


def test_watchdog_observes_stale_pending_invocation_without_process_identity():
    now = datetime.now(UTC)
    old = now - timedelta(minutes=10)
    run = _run(updated_at=old)
    run.current_stage = "PROPOSAL_REVIEW"
    events = [
        SimpleNamespace(
            event_type="STAGE_INVOCATION_STARTED",
            from_stage="PROPOSAL_REVIEW",
            to_stage="PROPOSAL_REVIEW",
            created_at=old,
            evidence_references={
                "attempt_id": "att-never-spawned",
                "started_at": old.isoformat(),
                "candidate": {"stage": "PROPOSAL_REVIEW"},
            },
        )
    ]

    obs = WatchdogObservationService().observe(run, events, threshold_minutes=5, now=now)
    assert obs is not None
    assert obs["status"] == "OBSERVED"
    assert obs["evidence"]["child_process_state"] == "NONE"
    assert obs["evidence"]["process_absence_proven"] is True


def test_watchdog_supports_list_and_dict_required_ci_checks_and_records_run_context():
    now = datetime.now(UTC)
    run_list_pending = _run(updated_at=now - timedelta(minutes=11))
    run_list_pending.current_stage = "PR1_PENDING"
    run_list_pending.stop_details = {
        "required_project_ci_checks": [
            {"check_name": "PR validation gate", "status": "in_progress", "conclusion": None}
        ]
    }
    assert WatchdogObservationService().observe(run_list_pending, [], threshold_minutes=5, now=now) is None

    run_list_done = _run(updated_at=now - timedelta(minutes=11))
    run_list_done.current_stage = "PR1_PENDING"
    run_list_done.stop_details = {
        "required_project_ci_checks": [
            {"check_name": "PR validation gate", "status": "completed", "conclusion": "success"}
        ]
    }
    obs = WatchdogObservationService().observe(run_list_done, [], threshold_minutes=5, now=now)
    assert obs is not None
    assert obs["root_cause"] == "no_recent_activity"
    assert obs["evidence"]["run_context"]["required_project_ci_checks"] == run_list_done.stop_details["required_project_ci_checks"]


def test_is_pr_ready_for_merge_attempt_distinguishes_actionable_states():
    from minime.services.watchdog_service import is_pr_ready_for_merge_attempt

    assert is_pr_ready_for_merge_attempt(None) is False
    assert is_pr_ready_for_merge_attempt({"state": "open", "mergeable": True, "mergeable_state": "blocked"}) is False
    assert is_pr_ready_for_merge_attempt({"state": "open", "mergeable": True, "mergeable_state": "clean", "is_draft": True}) is False
    assert is_pr_ready_for_merge_attempt({"state": "open", "mergeable": True, "mergeable_state": "clean", "is_draft": False}) is True
    assert is_pr_ready_for_merge_attempt({"state": "open", "mergeable": False, "mergeable_state": "dirty"}) is True
    assert is_pr_ready_for_merge_attempt({"state": "closed", "is_merged": True}) is True


def test_fetch_pr1_state_for_watchdog_resolves_repo_from_provider_connections():
    from contextlib import nullcontext
    from minime.services.watchdog_service import fetch_pr1_state_for_watchdog

    captured: dict[str, object] = {}

    class _Adapter:
        def get_pull_request_details(self, *, repository: str, pr_number: int):
            captured["repository"] = repository
            captured["pr_number"] = pr_number
            return SimpleNamespace(data={"number": pr_number, "mergeable": True, "mergeable_state": "clean"})

    class _Registry:
        def acquire(self, project, connection_type):
            return nullcontext(_Adapter())

    project = SimpleNamespace(
        provider_connections={"git_pr": {"repository_url": "silverberdi/mini-me"}}
    )
    uow = SimpleNamespace(projects=SimpleNamespace(get_by_id=lambda pid: project))
    run = SimpleNamespace(
        project_id="mini-me",
        current_stage="PR1_PENDING",
        stop_details={"pr1_number": 886},
    )
    data = fetch_pr1_state_for_watchdog(uow, run, _Registry())
    assert captured == {"repository": "silverberdi/mini-me", "pr_number": 886}
    assert data == {"number": 886, "mergeable": True, "mergeable_state": "clean"}

    run_pr2 = SimpleNamespace(
        project_id="mini-me",
        current_stage="PR2_PENDING",
        stop_details={"pr2_number": 893},
    )
    data_pr2 = fetch_pr1_state_for_watchdog(uow, run_pr2, _Registry())
    assert captured == {"repository": "silverberdi/mini-me", "pr_number": 893}
    assert data_pr2 == {"number": 893, "mergeable": True, "mergeable_state": "clean"}


def test_normalize_orphaned_readonly_stage_diagnosis_enables_playbook_g() -> None:
    obs = {
        "stage": "PROPOSAL_REVIEW",
        "root_cause": "orphaned_stage_process",
        "evidence": {"process_absence_proven": True, "job_log_count": 0},
    }
    structured = {
        "classification": "structural_improvement_required",
        "playbook": "none",
        "what_is_happening": "Child process disappeared in PROPOSAL_REVIEW.",
        "why_it_is_happening": "No logs emitted before exit.",
    }
    normalized = WatchdogObservationService._normalize_orphaned_readonly_stage_diagnosis(
        obs, structured
    )
    assert normalized["classification"] == "runtime_remediation"
    assert normalized["playbook"] == "G"
    assert normalized["recommended_action"] == "mechanical_retry"

    quota_structured = {
        **structured,
        "why_it_is_happening": "Provider returned 401 unauthorized or quota exceeded.",
    }
    preserved = WatchdogObservationService._normalize_orphaned_readonly_stage_diagnosis(
        obs, quota_structured
    )
    assert preserved["classification"] == "structural_improvement_required"
    assert preserved["playbook"] == "none"


def test_post_pr1_e2e_helpers_and_watchdog_suppression() -> None:
    from contextlib import nullcontext

    from minime.services.watchdog_service import (
        fetch_pr1_state_for_watchdog,
        is_post_pr1_e2e_pending,
        is_post_pr1_e2e_ready_to_advance,
    )

    assert is_post_pr1_e2e_pending({"post_pr1_e2e": {"status": "in_progress"}}) is True
    assert is_post_pr1_e2e_pending({"post_pr1_e2e": {"status": "queued"}}) is True
    assert is_post_pr1_e2e_pending({"post_pr1_e2e": {"status": "completed"}}) is False
    assert is_post_pr1_e2e_ready_to_advance({"post_pr1_e2e": {"status": "completed"}}) is True
    assert is_post_pr1_e2e_ready_to_advance({"post_pr1_e2e": {"status": "in_progress"}}) is False

    captured: dict[str, object] = {}

    class _Adapter:
        def get_check_run_status(self, *, repository: str, head_sha: str, check_name: str):
            captured["repository"] = repository
            captured["head_sha"] = head_sha
            captured["check_name"] = check_name
            return SimpleNamespace(
                data={"status": "in_progress", "conclusion": None, "name": check_name}
            )

    class _Registry:
        def acquire(self, project, connection_type):
            return nullcontext(_Adapter())

    project = SimpleNamespace(
        provider_connections={"git_pr": {"repository_url": "Pilopia/multiplo"}},
        deployment_preview={
            "enabled": True,
            "environment_name": "staging",
            "e2e_check_name": "e2e-staging",
        },
    )
    uow = SimpleNamespace(projects=SimpleNamespace(get_by_id=lambda pid: project))
    run = SimpleNamespace(
        id="run-post-e2e-1",
        project_id="multiplo",
        current_stage="POST_PR1_E2E_PENDING",
        status="RUNNING",
        human_gate=None,
        updated_at=datetime.now(UTC) - timedelta(minutes=12),
        stop_details={"pr1_merge_commit_sha": "62b2d020748f9970dd672cfa7de3260557222085"},
    )
    pr_state = fetch_pr1_state_for_watchdog(uow, run, _Registry())
    assert captured == {
        "repository": "Pilopia/multiplo",
        "head_sha": "62b2d020748f9970dd672cfa7de3260557222085",
        "check_name": "e2e-staging",
    }
    assert is_post_pr1_e2e_pending(pr_state) is True

    service = WatchdogObservationService()
    obs = service.observe(
        run,
        events=[],
        now=datetime.now(UTC),
        threshold_minutes=5,
        pr_state=pr_state,
    )
    assert obs is None


@pytest.mark.asyncio
async def test_add_semantic_diagnosis_deterministic_verifying_retry_and_auth_guard() -> None:
    service = WatchdogObservationService()
    run = SimpleNamespace(
        run_id="run-verify-1",
        project_id="mini-me",
        change_name="req-867",
        current_stage="VERIFYING",
        current_candidate_sha="f70964a466d1700b0119c115785409de7378b020",
        status="RUNNING",
        human_gate=None,
        stop_details={},
    )
    obs = {
        "project_id": "mini-me",
        "run_id": "run-verify-1",
        "change_name": "req-867",
        "stage": "VERIFYING",
        "candidate_sha": "f70964a466d1700b0119c115785409de7378b020",
        "root_cause": "no_recent_activity",
        "status": "OBSERVED",
        "evidence": {
            "attempt_id": None,
            "child_process_state": "NONE",
            "process_absence_proven": True,
        },
    }
    diagnosed = await service.add_semantic_diagnosis(
        obs,
        settings={"enabled": True},
        worktree_path=None,
        human_payload=None,
    )
    assert (
        diagnosed["evidence"]["semantic_model_status"]
        == "SKIPPED_DETERMINISTIC_VERIFYING_RETRY"
    )
    assert diagnosed["evidence"]["semantic_structured"]["classification"] == "runtime_remediation"
    assert diagnosed["evidence"]["semantic_structured"]["recommended_action"] == "mechanical_retry"
    blocked, _ = WatchdogObservationService.is_semantic_recovery_blocked(diagnosed)
    assert blocked is False
    eligible, _ = WatchdogObservationService.mechanical_recovery_eligibility(run, diagnosed)
    assert eligible is True

    auth_obs = {
        **obs,
        "evidence": {
            "attempt_id": None,
            "child_process_state": "NONE",
            "last_failure_error": "Provider returned 401 unauthorized",
        },
    }
    auth_diagnosed = await service.add_semantic_diagnosis(
        auth_obs,
        settings={"enabled": True},
        worktree_path=None,
        human_payload=None,
    )
    assert auth_diagnosed["evidence"].get("semantic_model_status") != "SKIPPED_DETERMINISTIC_VERIFYING_RETRY"


