from __future__ import annotations

from types import SimpleNamespace

import pytest

from minime.api.app import request_run_watchdog_diagnosis


@pytest.mark.asyncio
async def test_manual_watchdog_recovery_is_accepted_through_scheduler_wakeup(monkeypatch):
    import minime.services.watchdog_service as watchdog_module

    run = SimpleNamespace(
        run_id="run-1",
        project_id="project-1",
        is_active=True,
        active_job_id="job-1",
    )
    observation = {
        "id": "diagnosis-1",
        "run_id": "run-1",
        "project_id": "project-1",
        "stage": "IMPLEMENTING",
        "candidate_sha": "a" * 40,
        "candidate_generation": 1,
        "status": "OBSERVED",
    }
    monkeypatch.setattr(
        watchdog_module.WatchdogObservationService,
        "observe",
        lambda *_args, **_kwargs: dict(observation),
    )

    async def add_semantic_diagnosis(self, result, _settings, *, worktree_path):
        assert worktree_path == "/managed/worktree"
        return result

    monkeypatch.setattr(
        watchdog_module.WatchdogObservationService,
        "add_semantic_diagnosis",
        add_semantic_diagnosis,
    )

    executed: list[tuple[object, dict[str, object]]] = []

    class Session:
        def execute(self, statement, parameters):
            executed.append((statement, parameters))

    class WatchdogRepository:
        def get_settings(self):
            return {
                "mode": "mechanical_remediation",
                "inactivity_threshold_minutes": 15,
            }

        def get_by_run_stage_generation(self, *_args):
            return None

        def save_diagnosis(self, value):
            return {**value, "id": "diagnosis-1"}

    uow = SimpleNamespace(
        session=Session(),
        orchestration_runs=SimpleNamespace(get_by_id=lambda _run_id: run),
        orchestration_stage_events=SimpleNamespace(list_by_run=lambda _run_id: []),
        job_logs=SimpleNamespace(list_by_job=lambda *_args, **_kwargs: []),
        watchdog=WatchdogRepository(),
        orchestration_worktree_ownerships=SimpleNamespace(
            get_by_job_id=lambda _job_id: SimpleNamespace(
                canonical_worktree_path="/managed/worktree"
            )
        ),
        commit=lambda: None,
    )

    response = await request_run_watchdog_diagnosis(
        "project-1", "run-1", object(), uow
    )

    assert response["status"] == "accepted"
    assert response["result"] == "recovery_queued"
    assert response["diagnosis"]["candidate_sha"] == "a" * 40
    assert len(executed) == 1
    assert executed[0][1]["channel"] == "minime_scheduler_wakeup"
    assert '"reason":"watchdog_diagnosis"' in executed[0][1]["payload"]


@pytest.mark.asyncio
async def test_dirty_implementing_orphan_gets_gate_before_semantic_structural_diagnosis(
    tmp_path, monkeypatch
):
    import subprocess
    from datetime import UTC, datetime, timedelta
    from tests.conftest import InMemoryPersistenceUnitOfWork
    from minime.domain.enums import OrchestrationStage, WorktreeCreationState
    from minime.domain.models import (
        OrchestrationRun,
        OrchestrationStageEvent,
        OrchestrationWorktreeOwnership,
    )
    from minime.services.watchdog_service import PARTIAL_IMPLEMENTING_RECOVERY_GATE
    from minime.api.app import WatchdogDiagnosisRequest
    import minime.services.watchdog_service as watchdog_module

    worktree = tmp_path / "managed-worktree"
    worktree.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=worktree, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=worktree, check=True)
    (worktree / "source.py").write_text("value = 'base'\n")
    subprocess.run(["git", "add", "source.py"], cwd=worktree, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=worktree, check=True, capture_output=True)
    candidate_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=worktree, text=True
    ).strip()
    (worktree / "source.py").write_text("value = 'partial'\n")

    uow = InMemoryPersistenceUnitOfWork()
    run_id = "api-partial-implementing-run"
    project_id = "api-partial-implementing-project"
    job_id = "api-partial-implementing-job"
    stale_at = datetime.now(UTC) - timedelta(minutes=10)
    run = OrchestrationRun(
        run_id=run_id,
        project_id=project_id,
        change_name="issue-674",
        base_sha=candidate_sha,
        current_candidate_sha=None,
        current_generation=1,
        current_stage=OrchestrationStage.IMPLEMENTING,
        active_job_id=job_id,
        is_active=True,
        updated_at=stale_at,
    )
    uow.orchestration_runs.save(run)
    uow.watchdog = SimpleNamespace(
        get_settings=lambda: {
            "mode": "diagnostic_only",
            "inactivity_threshold_minutes": 15,
        },
        get_by_event_identity=lambda _event_identity: None,
        get_by_run_stage_generation=lambda *_args: None,
        save_diagnosis=lambda value: {**value, "id": "partial-implementing-diagnosis"},
    )
    uow.orchestration_worktree_ownerships.save(OrchestrationWorktreeOwnership(
        project_id=project_id,
        job_id=job_id,
        run_id=run_id,
        change_name="issue-674",
        canonical_worktree_path=str(worktree.resolve()),
        source_repository_identity="github.com/test/fixture",
        source_base_sha=candidate_sha,
        branch="main",
        creation_state=WorktreeCreationState.CREATED,
    ))
    attempt_id = "api-orphan-attempt"
    candidate = {
        "run_id": run_id,
        "stage": "APPLY",
        "worktree": str(worktree.resolve()),
        "branch": "main",
        "generation": 1,
        "candidate_sha": candidate_sha,
        "candidate_fingerprint": "entry-fingerprint",
        "fingerprint": "entry-identity",
    }
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_STARTED",
        created_at=stale_at,
        evidence_references={
            "attempt_id": attempt_id,
            "claim_key": f"stage-invocation:{run_id}:APPLY:entry-identity",
            "candidate": candidate,
            "coordinator_process": {"status": "AVAILABLE", "host": "host", "boot_id": "boot", "pid": 100, "start_marker": "one"},
            "recovery_count": 0,
        },
    ))
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_PROCESS_STARTED",
        created_at=stale_at,
        evidence_references={
            "attempt_id": attempt_id,
            "process_identity": {"status": "AVAILABLE", "host": "host", "boot_id": "boot", "pid": 101, "start_marker": "two"},
        },
    ))
    monkeypatch.setattr(watchdog_module, "process_identity_state", lambda _identity: "GONE")

    async def forbidden_semantic_diagnosis(*_args, **_kwargs):
        raise AssertionError("Dirty orphan must be gated before semantic diagnosis")

    monkeypatch.setattr(
        watchdog_module.WatchdogObservationService,
        "add_semantic_diagnosis",
        forbidden_semantic_diagnosis,
    )
    response = await request_run_watchdog_diagnosis(
        project_id,
        run_id,
        WatchdogDiagnosisRequest(force=False, threshold_minutes=1),
        object(),
        uow,
    )

    assert response["result"] == "human_intervention_required"
    assert response["diagnosis"]["root_cause"] == "orphaned_stage_process"
    assert response["diagnosis"]["status"] == "HUMAN_REQUIRED"
    persisted_run = uow.orchestration_runs.get_by_id(run_id)
    assert persisted_run.stop_details["human_payload"]["gate"] == PARTIAL_IMPLEMENTING_RECOVERY_GATE
    assert len(persisted_run.stop_details["human_payload"]["options"]) == 2
    assert (worktree / "source.py").read_text() == "value = 'partial'\n"
