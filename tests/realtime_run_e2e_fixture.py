"""Create and mutate one isolated Run for the real browser SSE integration test."""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, delete, text, update
from sqlalchemy.orm import sessionmaker

from minime.db.models import (
    AuthorizedOperatorModel,
    AuthSessionModel,
    BudgetReservationModel,
    JobModel,
    OpenRouterPricingSnapshotModel,
    OrchestrationRunModel,
    OrchestrationStageEventModel,
    ProjectModel,
    RecoveryClaimModel,
    WatchdogDiagnosisModel,
)
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import HumanGate, OrchestrationStage, OrchestrationStopOutcome
from minime.domain.models import (
    AuthorizedOperator,
    BudgetLedgerEntry,
    BudgetReservation,
    Job,
    OpenRouterPricingSnapshot,
    OrchestrationRun,
    Project,
)
from minime.services.auth_service import SessionManager
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher


def _engine():
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url:
        raise RuntimeError("MINIME_DATABASE_URL is required for the PostgreSQL browser E2E")
    engine = create_engine(database_url, pool_pre_ping=True)
    with engine.connect() as connection:
        database_name = connection.execute(text("SELECT current_database()")).scalar_one()
    normalized_name = database_name.lower()
    if "test" not in normalized_name and not normalized_name.startswith("minime_f3_e2e_"):
        engine.dispose()
        raise RuntimeError("Refusing to use a database not identified as test or dedicated F3 E2E")
    return engine


def main() -> None:
    engine = _engine()
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    command = sys.argv[1]
    project_id, run_id = sys.argv[2:4]
    session = session_factory()
    try:
        uow = PostgresPersistenceUnitOfWork(session)
        if command == "create":
            operator_email = f"{project_id}@example.test"
            uow.projects.save(
                Project(project_id=project_id, display_name="Realtime SSE E2E", repository="test/realtime-sse")
            )
            uow.authorized_operators.save(
                AuthorizedOperator(email=operator_email, display_name="Realtime E2E")
            )
            uow.orchestration_runs.save(
                OrchestrationRun(
                    run_id=run_id,
                    project_id=project_id,
                    change_name="issue-366-realtime-e2e",
                    base_sha="test-base",
                    current_stage=OrchestrationStage.ADMITTED,
                    resumable_stage=OrchestrationStage.ADMITTED,
                    is_active=True,
                )
            )
            token, _ = SessionManager(uow).create_session(operator_email)
            print(json.dumps({"token": token}))
        elif command == "transition":
            stage = OrchestrationStage(sys.argv[4])
            # Other browser specs use the deterministic human-gate fixtures
            # and may leave an async request finishing after their cleanup.
            # Clear only those test-owned claims before exercising this
            # isolated listener scenario; never release an unrelated Run.
            dispatcher = DurableSequentialDispatcher(session)
            dispatcher.release_run("e2e-human-gate-run")
            dispatcher.release_run("e2e-pwa-human-gate-run")
            session.flush()
            listener_ready = False
            for _ in range(100):
                with engine.connect() as connection:
                    listener_ready = bool(
                        connection.execute(
                            text(
                                "SELECT 1 FROM pg_stat_activity "
                                "WHERE datname = current_database() "
                                "AND application_name = 'minime-api-run-event-listener' "
                                "AND pid <> pg_backend_pid() LIMIT 1"
                            )
                        ).scalar_one_or_none()
                    )
                if listener_ready:
                    break
                time.sleep(0.1)
            if not listener_ready:
                raise RuntimeError("API PostgreSQL event listener did not become ready")
            run = uow.orchestration_runs.get_by_id(run_id)
            if run is None or run.project_id != project_id:
                raise RuntimeError("E2E Run was not found in the expected project")
            run.current_stage = stage
            run.resumable_stage = stage
            uow.orchestration_runs.save(run)
            session.flush()
            first = dispatcher.take(
                run_id=run_id,
                stage=stage.value,
                generation=run.current_generation or 1,
                candidate_sha=run.current_candidate_sha,
                owner_instance_id=f"reconnect-fixture:{run_id}",
                process_identity={"pid": 2147483647},
            )
            if first.lease is None:
                raise RuntimeError(f"Fixture could not durably admit dispatch: {first.reason}")
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.in_([
                    DurableSequentialDispatcher.project_claim_key(project_id), first.lease.claim_key
                ])
            ).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            recovered = dispatcher.reconcile_pending(
                owner_instance_id=f"reconnect-recovery:{run_id}",
                process_state=lambda _: "GONE",
            )
            successor = next((item.lease for item in recovered if item.lease is not None), None)
            if successor is None:
                raise RuntimeError("Fixture could not recover a durable successor dispatch")
            dispatcher.complete(
                successor,
                status="PAUSED",
                evidence={"fixture": "browser-reconnect", "observed": True},
            )
            dispatcher.release(successor)
            uow.commit()
            # This timestamp is intentionally emitted only after the durable
            # commit returns. Browser timing must not include fixture startup,
            # SQL execution, claim recovery, or subprocess overhead.
            print(json.dumps({"committed_at_epoch_ms": time.time_ns() // 1_000_000}))
        elif command == "gate-create":
            run = uow.orchestration_runs.get_by_id(run_id)
            if run is None or run.project_id != project_id:
                raise RuntimeError("E2E Run was not found in the expected project")
            uow.orchestration_runs.update_stop_outcome(
                run_id,
                OrchestrationStopOutcome.NEEDS_HUMAN,
                HumanGate.NEEDS_HUMAN,
                "Choose CONTINUE_CANDIDATE or preserve the candidate.",
                {
                    "human_payload": {
                        "gate_id": f"{run_id}-gate-1",
                        "gate": "e2e_native_choice",
                        "stage": run.current_stage.value,
                        "question": "Choose CONTINUE_CANDIDATE or preserve the candidate.",
                        "question_es": "Elige CONTINUE_CANDIDATE o conserva el candidato.",
                        "options": [
                            {"id": "continue", "label": "Continue candidate", "response_text": "CONTINUE_CANDIDATE"},
                            {"id": "preserve", "label": "Preserve candidate", "response_text": "PRESERVE_CANDIDATE"},
                        ],
                        "options_es": ["Continuar con el candidato", "Conservar el candidato"],
                        "options_source": "native",
                    }
                },
                is_active=True,
            )
            uow.commit()
        elif command == "gate-resolve":
            run = uow.orchestration_runs.get_by_id(run_id)
            if run is None or run.project_id != project_id:
                raise RuntimeError("E2E Run was not found in the expected project")
            details = dict(run.stop_details or {})
            details.pop("human_payload", None)
            details["resolved_human_gates"] = [
                {"gate_id": f"{run_id}-gate-1", "response": "CONTINUE_CANDIDATE"}
            ]
            uow.orchestration_runs.update_stop_outcome(
                run_id, None, None, None, details, is_active=True
            )
            uow.commit()
        elif command == "budget-create":
            job_id = f"{run_id}-job"
            snapshot_id = f"{run_id}-snapshot"
            uow.jobs.save(Job(
                job_id=job_id,
                project_id=project_id,
                change_name="issue-731-e2e",
                implementer_role="implementer",
            ))
            uow.pricing_snapshots.save(OpenRouterPricingSnapshot(
                snapshot_id=snapshot_id,
                canonical_model_identity="e2e-model",
                routed_model_identity="e2e-model",
                prompt_price_per_token="0.000001",
                output_price_per_token="0.000001",
            ))
            session.flush()
            reservation = BudgetReservation(
                project_id=project_id,
                job_id=job_id,
                run_id=run_id,
                change_id="issue-731-e2e",
                role="implementer",
                canonical_model_identity="e2e-model",
                reserved_amount_usd="1.25",
                status="reserved",
                pricing_snapshot_id=snapshot_id,
            )
            uow.budget_reservations.save(reservation)
            uow.commit()
            print(reservation.reservation_id)
        elif command == "budget-consume":
            reservation = uow.budget_reservations.list_by_project(project_id)[0]
            if reservation.run_id != run_id:
                raise RuntimeError("E2E reservation was not found for the expected Run")
            reservation.status = "consumed"
            reservation.consumed_input_tokens = 170
            reservation.consumed_output_tokens = 31
            reservation.consumed_amount_usd = "0.42"
            uow.budget_reservations.save(reservation)
            uow.commit()
        elif command == "ledger-create":
            reservation = uow.budget_reservations.list_by_project(project_id)[0]
            uow.budget_ledger.save(BudgetLedgerEntry(
                project_id=project_id,
                job_id=reservation.job_id,
                change_id=reservation.change_id,
                reservation_id=reservation.reservation_id,
                provider="openrouter",
                billing_origin="openrouter",
                role="implementer",
                canonical_model_identity="e2e-model",
                amount_usd="0.42",
                entry_type="SETTLEMENT",
                usage_identity=f"issue731-e2e:{run_id}",
                source="isolated-e2e",
            ))
            uow.commit()
        elif command == "project-rename":
            project = uow.projects.get_by_id(project_id)
            if project is None:
                raise RuntimeError("E2E project was not found")
            project.display_name = "Project changed by independent writer"
            uow.projects.save(project)
            uow.commit()
        elif command == "diagnosis-create":
            uow.watchdog.save_diagnosis({
                "project_id": project_id,
                "run_id": run_id,
                "change_name": "issue-731-e2e",
                "stage": "IMPLEMENTING",
                "candidate_generation": 1,
                "status": "observed",
                "root_cause": "reactive-e2e",
                "affected_component": "Mejora Continua",
                "summary": "Diagnosis delivered by the independent writer process",
                "improvement_suggestion": "Revisar el comportamiento reactivo.",
                "evidence": {"source": "isolated-e2e"},
            })
            uow.commit()
        elif command == "recover-listener":
            with engine.begin() as connection:
                pid = connection.execute(
                    text(
                        "SELECT pid FROM pg_stat_activity "
                        "WHERE datname = current_database() "
                        "AND application_name = 'minime-api-run-event-listener' "
                        "AND pid <> pg_backend_pid() LIMIT 1"
                    )
                ).scalar_one_or_none()
                if pid is None:
                    raise RuntimeError("API PostgreSQL event listener is not connected")
                terminated = connection.execute(
                    text("SELECT pg_terminate_backend(:pid)"), {"pid": pid}
                ).scalar_one()
                if not terminated:
                    raise RuntimeError("PostgreSQL refused to terminate the test listener")
        elif command == "cleanup":
            session.rollback()
            DurableSequentialDispatcher(session).release_run(run_id)
            session.flush()
            session.execute(
                delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id)
            )
            session.execute(
                delete(BudgetReservationModel).where(BudgetReservationModel.project_id == project_id)
            )
            session.execute(delete(JobModel).where(JobModel.project_id == project_id))
            session.execute(
                delete(OpenRouterPricingSnapshotModel).where(
                    OpenRouterPricingSnapshotModel.id.like(f"{run_id}-%")
                )
            )
            session.execute(
                delete(WatchdogDiagnosisModel).where(WatchdogDiagnosisModel.project_id == project_id)
            )
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
            session.execute(
                delete(AuthSessionModel).where(
                    AuthSessionModel.operator_email == f"{project_id}@example.test"
                )
            )
            session.execute(
                delete(AuthorizedOperatorModel).where(
                    AuthorizedOperatorModel.email == f"{project_id}@example.test"
                )
            )
            session.commit()
        else:
            raise ValueError(f"Unknown fixture command: {command}")
    finally:
        session.close()
        engine.dispose()


if __name__ == "__main__":
    main()
