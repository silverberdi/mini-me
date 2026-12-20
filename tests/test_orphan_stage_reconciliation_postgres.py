"""Isolated PostgreSQL tests for safe orphaned stage invocation reconciliation and cancellation."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from minime.db.models import RecoveryClaimModel
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import (
    ExternalActionStatus,
    ExternalActionType,
    JobStatus,
    OperatorActionType,
    OrchestrationStage,
    OrchestrationStopOutcome,
)
from minime.domain.models import (
    BudgetReservation,
    Job,
    OpenRouterPricingSnapshot,
    OrchestrationExternalAction,
    OrchestrationRun,
    OrchestrationStageEvent,
    Project,
)
from minime.services.agent_confinement import process_identity
from minime.services.run_cancellation_service import RunCancellationError, RunCancellationService

DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="MINIME_TEST_DATABASE_URL must target an isolated PostgreSQL test database",
)


def _cleanup(engine, *, project_id: str, run_id: str, snapshot_id: str | None = None) -> None:
    with engine.begin() as conn:
        conn.execute(text("delete from operator_action_records where run_id = :r"), {"r": run_id})
        conn.execute(text("delete from budget_reservations where run_id = :r"), {"r": run_id})
        conn.execute(text("delete from orchestration_external_actions where run_id = :r"), {"r": run_id})
        conn.execute(text("delete from orchestration_stage_events where run_id = :r"), {"r": run_id})
        conn.execute(text("delete from recovery_claims where claim_key like :p"), {"p": f"%{run_id}%"})
        conn.execute(text("delete from orchestration_runs where id = :r"), {"r": run_id})
        conn.execute(text("delete from jobs where project_id = :p"), {"p": project_id})
        if snapshot_id:
            conn.execute(
                text("delete from openrouter_pricing_snapshots where id = :s"), {"s": snapshot_id}
            )
        conn.execute(text("delete from events where project_id = :p"), {"p": project_id})
        conn.execute(text("delete from projects where id = :p"), {"p": project_id})


def _seed_orphaned_exploring_run(
    session,
    *,
    project_id: str,
    run_id: str,
    job_id: str,
    snapshot_id: str,
    claim_key: str,
    attempt_id: str,
    coordinator_process: dict,
    lease_expires_at: datetime,
    consumed_requests: int = 0,
    external_status: str = "AMBIGUOUS",
    remote_identifier: str | None = None,
) -> None:
    uow = PostgresPersistenceUnitOfWork(session)
    uow.projects.save(
        Project(project_id=project_id, display_name="Multiplo Orphan Test", repository="Pilopia/multiplo")
    )
    uow.flush()
    uow.jobs.save(
        Job(
            job_id=job_id,
            project_id=project_id,
            change_name="req-254-footer-svg",
            status=JobStatus.RUNNING,
            implementer_role="thinking",
        )
    )
    uow.flush()
    uow.pricing_snapshots.save(
        OpenRouterPricingSnapshot(
            snapshot_id=snapshot_id,
            canonical_model_identity="openrouter/minimax/minimax-m4",
            routed_model_identity="openrouter/minimax/minimax-m4",
            prompt_price_per_token=Decimal("0.0000008"),
            output_price_per_token=Decimal("0.0000031"),
            source="openrouter_catalog_api",
            provider="openrouter",
            account_fingerprint="a" * 64,
            billing_origin="openrouter",
        )
    )
    uow.flush()
    uow.orchestration_runs.save(
        OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name="req-254-footer-svg",
            base_sha="main",
            current_stage=OrchestrationStage.EXPLORING,
            resumable_stage=OrchestrationStage.EXPLORING,
            active_job_id=job_id,
            is_active=True,
        )
    )
    uow.flush()
    session.add(
        RecoveryClaimModel(
            claim_key=claim_key,
            owner_instance_id="stage:EXPLORE:dead-worker",
            fence_token=1,
            claimed_at=lease_expires_at - timedelta(minutes=2),
            heartbeat_at=lease_expires_at - timedelta(minutes=2),
            lease_expires_at=lease_expires_at,
            released_at=None,
        )
    )
    uow.orchestration_stage_events.save(
        OrchestrationStageEvent(
            run_id=run_id,
            from_stage=OrchestrationStage.EXPLORING,
            to_stage=OrchestrationStage.EXPLORING,
            event_type="STAGE_INVOCATION_STARTED",
            actor="system",
            evidence_references={
                "attempt_id": attempt_id,
                "claim_key": claim_key,
                "coordinator_process": coordinator_process,
            },
        )
    )
    uow.orchestration_external_actions.reserve(
        OrchestrationExternalAction(
            run_id=run_id,
            action_type=ExternalActionType.OPENSPEC_EXPLORE_DISPATCH,
            action_key=f"explore:{run_id}:{attempt_id}",
            target_identity=f"{project_id}:254:opencode",
            request_fingerprint="f" * 64,
            status=ExternalActionStatus(external_status),
            remote_identifier=remote_identifier,
        )
    )
    uow.budget_reservations.save(
        BudgetReservation(
            project_id=project_id,
            job_id=job_id,
            run_id=run_id,
            change_id="req-254-footer-svg",
            role="thinking",
            canonical_model_identity="openrouter/minimax/minimax-m4",
            reserved_amount_usd=Decimal("1.622145"),
            status="RESERVED",
            pricing_snapshot_id=snapshot_id,
            provider="openrouter",
            account_fingerprint="a" * 64,
            stage="EXPLORE",
            billing_origin="openrouter",
            idempotency_key=f"opencode-stage:{run_id}:EXPLORE:thinking",
            consumed_requests=consumed_requests,
            consumed_amount_usd=Decimal("0.001") if consumed_requests else Decimal("0"),
        )
    )
    uow.commit()


@pytest.mark.asyncio
async def test_reconcile_orphaned_exploring_run_then_official_cancel_succeeds_without_duplicates() -> None:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    run_id, job_id, snapshot_id, attempt_id = (str(uuid4()) for _ in range(4))
    claim_key = f"stage-invocation:{run_id}:EXPLORE:{'a' * 64}"
    current_proc = process_identity()
    dead_prior_boot_proc = {
        "status": "AVAILABLE",
        "host": current_proc["host"],
        "boot_id": f"prior-boot-{uuid4().hex[:8]}",
        "pid": 541610,
        "pgid": 541610,
        "start_marker": "2433632",
    }
    try:
        with Session() as s:
            _seed_orphaned_exploring_run(
                s,
                project_id=project_id,
                run_id=run_id,
                job_id=job_id,
                snapshot_id=snapshot_id,
                claim_key=claim_key,
                attempt_id=attempt_id,
                coordinator_process=dead_prior_boot_proc,
                lease_expires_at=datetime.now(UTC) - timedelta(hours=1),
            )

        reconcile_key = f"reconcile-{uuid4().hex[:8]}"
        cancel_key = f"cancel-{uuid4().hex[:8]}"
        with Session() as s:
            uow = PostgresPersistenceUnitOfWork(s)
            svc = RunCancellationService(uow)
            # Cancellation before reconciliation must still be rejected.
            with pytest.raises(RunCancellationError, match="active job"):
                await svc.cancel(
                    project_id=project_id,
                    run_id=run_id,
                    reason="Premature cancel",
                    actor_identity="operator@example.com",
                    source_interface="cli",
                    idempotency_key=f"pre-{cancel_key}",
                )

            rec1 = svc.reconcile_orphaned_stage_invocation(
                project_id=project_id,
                run_id=run_id,
                reason="Dead worker from prior boot",
                actor_identity="operator@example.com",
                source_interface="cli",
                idempotency_key=reconcile_key,
            )
            assert rec1["status"] == "RECONCILED"
            assert rec1["abandoned_attempts"] == [attempt_id]
            assert rec1["released_claims"] == [claim_key]
            assert rec1["unbound_job_id"] == job_id

            # Idempotent retry of reconciliation produces no duplicates.
            rec2 = svc.reconcile_orphaned_stage_invocation(
                project_id=project_id,
                run_id=run_id,
                reason="Dead worker from prior boot",
                actor_identity="operator@example.com",
                source_interface="cli",
                idempotency_key=reconcile_key,
            )
            assert rec2 == rec1

            # Official cancellation now succeeds and is idempotent.
            can1 = await svc.cancel(
                project_id=project_id,
                run_id=run_id,
                reason="Restart after orphan reconciliation",
                actor_identity="operator@example.com",
                source_interface="cli",
                idempotency_key=cancel_key,
            )
            assert can1["status"] == "CANCELLED"
            can2 = await svc.cancel(
                project_id=project_id,
                run_id=run_id,
                reason="Restart after orphan reconciliation",
                actor_identity="operator@example.com",
                source_interface="cli",
                idempotency_key=cancel_key,
            )
            assert can2 == can1

        with Session() as verify_s:
            verify_uow = PostgresPersistenceUnitOfWork(verify_s)
            run = verify_uow.orchestration_runs.get_by_id(run_id)
            assert run is not None
            assert run.is_active is False
            assert run.active_job_id is None
            assert run.stop_outcome == OrchestrationStopOutcome.CANCELLED

            job = verify_uow.jobs.get_by_id(job_id)
            assert job is not None
            assert job.status == JobStatus.CANCELLED

            claim = verify_uow.claims.get_by_key(claim_key)
            assert claim is not None
            assert claim.released_at is not None

            abandoned = [
                ev
                for ev in verify_uow.orchestration_stage_events.list_by_run(run_id)
                if ev.event_type == "STAGE_INVOCATION_ABANDONED"
            ]
            assert len(abandoned) == 1

            actions = verify_uow.operator_actions.list_by_run(run_id)
            assert sum(1 for a in actions if a.action_type == OperatorActionType.RECOVER_LOCKS) == 1
            assert sum(1 for a in actions if a.action_type == OperatorActionType.CANCEL) == 1
    finally:
        _cleanup(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


def test_reconcile_orphaned_stage_blocks_live_indeterminate_and_pending_effects() -> None:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    current_proc = process_identity()
    dead_proc = {
        "status": "AVAILABLE",
        "host": current_proc["host"],
        "boot_id": f"prior-boot-{uuid4().hex[:8]}",
        "pid": 541610,
        "pgid": 541610,
        "start_marker": "2433632",
    }
    cases = [
        ("live_process", current_proc, datetime.now(UTC) - timedelta(minutes=5), 0, "AMBIGUOUS", None, "alive or indeterminate"),
        ("indeterminate_process", {"status": "UNAVAILABLE"}, datetime.now(UTC) - timedelta(minutes=5), 0, "AMBIGUOUS", None, "alive or indeterminate"),
        ("active_lease", dead_proc, datetime.now(UTC) + timedelta(minutes=5), 0, "AMBIGUOUS", None, "still active"),
        ("pending_external", dead_proc, datetime.now(UTC) - timedelta(minutes=5), 0, "RESERVED", None, "pending or remote external"),
        ("consumed_budget", dead_proc, datetime.now(UTC) - timedelta(minutes=5), 1, "AMBIGUOUS", None, "consumed provider budget"),
    ]
    for label, proc, lease_exp, consumed, ext_status, remote_id, err_substr in cases:
        project_id = f"multiplo-{label[:8]}-{uuid4().hex[:6]}"
        run_id, job_id, snapshot_id, attempt_id = (str(uuid4()) for _ in range(4))
        claim_key = f"stage-invocation:{run_id}:EXPLORE:{'b' * 64}"
        try:
            with Session() as s:
                _seed_orphaned_exploring_run(
                    s,
                    project_id=project_id,
                    run_id=run_id,
                    job_id=job_id,
                    snapshot_id=snapshot_id,
                    claim_key=claim_key,
                    attempt_id=attempt_id,
                    coordinator_process=proc,
                    lease_expires_at=lease_exp,
                    consumed_requests=consumed,
                    external_status=ext_status,
                    remote_identifier=remote_id,
                )
            with Session() as s:
                svc = RunCancellationService(PostgresPersistenceUnitOfWork(s))
                with pytest.raises(RunCancellationError, match=err_substr):
                    svc.reconcile_orphaned_stage_invocation(
                        project_id=project_id,
                        run_id=run_id,
                        reason=f"Blocked case {label}",
                        actor_identity="operator@example.com",
                        source_interface="cli",
                        idempotency_key=f"block-{uuid4().hex[:8]}",
                    )
                run = PostgresPersistenceUnitOfWork(s).orchestration_runs.get_by_id(run_id)
                assert run is not None
                assert run.active_job_id == job_id
        finally:
            _cleanup(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
    engine.dispose()
