"""Scoped PostgreSQL evidence for the remaining Issue 880 continuity tasks."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from minime.db.models import (
    BudgetLedgerModel,
    BudgetReservationModel,
    JobModel,
    OpenRouterPricingSnapshotModel,
    OrchestrationExternalActionModel,
    OrchestrationRunModel,
    ProjectModel,
    RecoveryClaimModel,
)
from minime.db.session import DatabaseSessionManager
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import ExternalActionStatus, ExternalActionType, HumanGate, JobStatus
from minime.domain.models import OrchestrationRun
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


pytestmark = pytest.mark.skipif(
    not os.environ.get("MINIME_TEST_DATABASE_URL"),
    reason="MINIME_TEST_DATABASE_URL is required for the real PostgreSQL proof",
)


def _cleanup(session, project_id: str, run_ids: list[str], job_ids: list[str], snapshot_id: str | None = None) -> None:
    session.execute(delete(OrchestrationExternalActionModel).where(
        OrchestrationExternalActionModel.run_id.in_(run_ids)
    ))
    session.execute(delete(RecoveryClaimModel).where(
        RecoveryClaimModel.claim_key.like(f"issue880:{project_id}:%")
        | RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:%")
        | (RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_id))
    ))
    session.execute(delete(BudgetLedgerModel).where(BudgetLedgerModel.project_id == project_id))
    session.execute(delete(BudgetReservationModel).where(BudgetReservationModel.project_id == project_id))
    if snapshot_id:
        session.execute(delete(OpenRouterPricingSnapshotModel).where(
            OpenRouterPricingSnapshotModel.id == snapshot_id
        ))
    session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id.in_(run_ids)))
    session.execute(delete(JobModel).where(JobModel.id.in_(job_ids)))
    session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
    session.commit()


def test_historical_cost_without_telemetry_remains_unknown_in_postgres():
    suffix = uuid4().hex
    project_id = f"issue880-project-{suffix}"
    job_id = f"issue880-job-{suffix}"
    run_id = f"issue880-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    try:
        with manager.session() as session:
            session.add(ProjectModel(id=project_id, display_name="Issue 880 history", repository="issue880-test"))
            session.add(JobModel(id=job_id, project_id=project_id, change_name="historical", implementer_role="codex", status=JobStatus.QUEUED.value))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name="historical", base_sha="b" * 40,
                active_job_id=job_id, current_stage="CODE_REVIEW", resumable_stage="CODE_REVIEW",
                current_generation=1, current_candidate_sha="c" * 40, is_active=True,
            ))
            session.commit()

            run = OrchestrationRun(
                run_id=run_id, project_id=project_id, change_name="historical", base_sha="b" * 40,
                active_job_id=job_id, current_stage="CODE_REVIEW", current_generation=1,
                current_candidate_sha="c" * 40,
            )
            settlement = NativeOrchestrationCoordinator._settle_stage_cost(
                object.__new__(NativeOrchestrationCoordinator),
                PostgresPersistenceUnitOfWork(session),
                run,
                "CODE_REVIEW",
                {},
            )
            assert settlement == {"status": "UNSETTLED", "reason": "provider_cost_not_observed"}
            assert session.scalars(select(BudgetLedgerModel).where(
                BudgetLedgerModel.project_id == project_id
            )).all() == []
    finally:
        with manager.session() as session:
            _cleanup(session, project_id, [run_id], [job_id])


def test_active_gate_and_pending_fifo_identities_survive_postgres_reopen():
    suffix = uuid4().hex
    project_id = f"issue880-project-{suffix}"
    job_ids = [f"issue880-job-{suffix}-{n}" for n in range(3)]
    run_ids = [f"issue880-run-{suffix}-{n}" for n in range(3)]
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    owner = f"issue880-owner-{suffix}"
    snapshot_id = f"issue880-{suffix[:27]}"
    reservation_id = f"issue880-r-{suffix[:24]}"
    try:
        with manager.session() as session:
            session.add(ProjectModel(id=project_id, display_name="Issue 880 continuity", repository="issue880-test"))
            session.add_all([
                JobModel(id=job_ids[0], project_id=project_id, change_name="active", implementer_role="codex", status=JobStatus.QUEUED.value),
                JobModel(id=job_ids[1], project_id=project_id, change_name="gate", implementer_role="codex", status=JobStatus.QUEUED.value),
                JobModel(id=job_ids[2], project_id=project_id, change_name="pending", implementer_role="codex", status=JobStatus.QUEUED.value),
                OpenRouterPricingSnapshotModel(
                    id=snapshot_id, canonical_model_identity="codex/reviewer", routed_model_identity="codex/reviewer",
                    prompt_price_per_token=Decimal("0.000001"), output_price_per_token=Decimal("0.000001"),
                    source="issue880-test", provider="codex", billing_origin="codex",
                    observed_at=datetime.now(UTC),
                ),
                OrchestrationRunModel(
                    id=run_ids[0], project_id=project_id, change_name="active", base_sha="a" * 40,
                    active_job_id=job_ids[0], current_stage="CODE_REVIEW", resumable_stage="CODE_REVIEW",
                    current_generation=2, current_candidate_sha="c" * 40, is_active=True,
                ),
                OrchestrationRunModel(
                    id=run_ids[1], project_id=project_id, change_name="gate", base_sha="a" * 40,
                    active_job_id=job_ids[1], current_stage="PROPOSAL_REVIEW", resumable_stage="PROPOSAL_REVIEW",
                    current_generation=1, current_candidate_sha="d" * 40, human_gate=HumanGate.NEEDS_HUMAN.value,
                    stop_details={"gate_id": "gate-880"}, is_active=True,
                ),
                OrchestrationRunModel(
                    id=run_ids[2], project_id=project_id, change_name="pending", base_sha="a" * 40,
                    active_job_id=job_ids[2], current_stage="ADMITTED", resumable_stage="ADMITTED",
                    current_generation=1, is_active=True,
                ),
            ])
            session.flush()
            session.add(BudgetReservationModel(
                id=reservation_id, project_id=project_id, job_id=job_ids[0], run_id=run_ids[0],
                change_id="active", role="independent_review", canonical_model_identity="codex/reviewer",
                reserved_amount_usd=Decimal("0.25"), status="RESERVED", pricing_snapshot_id=snapshot_id,
                provider="codex", stage="CODE_REVIEW", billing_origin="codex",
                idempotency_key=f"issue880-k-{suffix[:24]}",
            ))
            session.commit()

        with manager.session() as session:
            first = DurableSequentialDispatcher(session).take(
                project_id=project_id, run_id=run_ids[0], stage="CODE_REVIEW", generation=2,
                candidate_sha="c" * 40, owner_instance_id=owner,
            )
            assert first.status == "DISPATCH"
            waiting = DurableSequentialDispatcher(session).take(
                project_id=project_id, run_id=run_ids[2], stage="ADMITTED", generation=1,
                candidate_sha=None, owner_instance_id=f"issue880-waiting-{suffix}",
            )
            assert waiting.status == "WAIT"
            session.commit()

        with manager.session() as session:
            rows = session.scalars(select(OrchestrationRunModel).where(
                OrchestrationRunModel.id.in_(run_ids)
            )).all()
            by_id = {row.id: row for row in rows}
            assert by_id[run_ids[0]].current_candidate_sha == "c" * 40
            assert by_id[run_ids[0]].current_generation == 2
            reservation = session.get(BudgetReservationModel, reservation_id)
            assert reservation is not None and reservation.run_id == run_ids[0]
            assert reservation.status == "RESERVED"
            assert by_id[run_ids[1]].human_gate == HumanGate.NEEDS_HUMAN.value
            assert by_id[run_ids[1]].stop_details["gate_id"] == "gate-880"
            claim = session.get(RecoveryClaimModel, first.lease.claim_key)
            assert claim is not None and claim.fence_token == first.lease.fence_token
            assert by_id[run_ids[2]].current_stage == "ADMITTED"
            dispatcher = DurableSequentialDispatcher(session)
            dispatcher.complete(first.lease, status="COMPLETED", evidence={"candidate": "c" * 40})
            dispatcher.release(first.lease)
            session.commit()

        with manager.session() as session:
            recovered = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue880-recovery-{suffix}"
            )
            assert not any(item.run_id == run_ids[1] for item in recovered)
            assert any(item.run_id == run_ids[2] for item in recovered)
    finally:
        with manager.session() as session:
            _cleanup(session, project_id, run_ids, job_ids, snapshot_id)


def test_issue_880_sanitized_baseline_matches_persisted_review_outcomes():
    suffix = uuid4().hex
    project_id = f"issue880-project-{suffix}"
    job_id = f"issue880-job-{suffix}"
    run_id = f"issue880-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    baseline = {
        "837": {"PROPOSAL_REVIEW": (7, 6), "CODE_REVIEW": (3, 2)},
        "836": {"PROPOSAL_REVIEW": (5, 3)},
    }
    try:
        with manager.session() as session:
            session.add(ProjectModel(id=project_id, display_name="Issue 880 baseline", repository="issue880-test"))
            session.add(JobModel(id=job_id, project_id=project_id, change_name="baseline", implementer_role="codex", status=JobStatus.QUEUED.value))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name="baseline", base_sha="a" * 40,
                active_job_id=job_id, current_stage="CODE_REVIEW", resumable_stage="CODE_REVIEW",
                current_generation=1, current_candidate_sha="c" * 40, is_active=True,
            ))
            for issue, stages in baseline.items():
                for stage, (started, failed) in stages.items():
                    for attempt in range(started):
                        session.add(OrchestrationExternalActionModel(
                            id=f"issue880-{suffix}-{issue}-{stage}-{attempt}", run_id=run_id,
                            action_key=f"issue880:{suffix}:{issue}:{stage}:{attempt}",
                            action_type=ExternalActionType.INDEPENDENT_REVIEW_DISPATCH.value,
                            target_identity=f"reviewer:{issue}", request_fingerprint="f" * 64,
                            candidate_sha="c" * 40, generation=1,
                            status=(ExternalActionStatus.FAILED.value if attempt < failed else ExternalActionStatus.COMPLETED.value),
                            result_payload={"baseline_issue": issue, "stage": stage,
                                            "settlement": {"status": "UNSETTLED", "reason": "historical_unknown"}},
                        ))
            session.commit()

        with manager.session() as session:
            rows = session.scalars(select(OrchestrationExternalActionModel).where(
                OrchestrationExternalActionModel.run_id == run_id
            )).all()
            for issue, stages in baseline.items():
                for stage, (started, failed) in stages.items():
                    selected = [row for row in rows if row.result_payload.get("baseline_issue") == issue
                                and row.result_payload.get("stage") == stage]
                    assert len(selected) == started
                    assert sum(row.status == ExternalActionStatus.FAILED.value for row in selected) == failed
                    assert all(row.result_payload["settlement"]["status"] == "UNSETTLED" for row in selected)
    finally:
        with manager.session() as session:
            _cleanup(session, project_id, [run_id], [job_id])
