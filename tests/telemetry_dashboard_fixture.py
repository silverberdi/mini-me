"""Seed and remove one deterministic proportional-autonomy browser observation."""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import OrchestrationStage, OrchestrationStopOutcome
from minime.domain.models import OrchestrationRun, OrchestrationStageEvent, Project
from minime.services.external_run_intervention_telemetry_service import (
    ExternalRunInterventionTelemetryService,
)


def main(action: str, suffix: str) -> None:
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url or "test" not in database_url.rsplit("/", 1)[-1].lower():
        raise RuntimeError("Refusing to seed anything except the configured test database")
    run_id = f"telemetry-dashboard-{suffix}"
    empty_project_id = f"telemetry-empty-{suffix}"
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        if action == "cleanup":
            with engine.begin() as connection:
                connection.execute(text("DELETE FROM orchestration_stage_events WHERE run_id = :run_id"), {"run_id": run_id})
                connection.execute(text("DELETE FROM orchestration_runs WHERE id = :run_id"), {"run_id": run_id})
                connection.execute(text("DELETE FROM projects WHERE id = :project_id"), {"project_id": empty_project_id})
            return
        now = datetime.now(UTC)
        with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(Project(
                project_id=empty_project_id,
                display_name="Telemetry empty E2E",
                repository=f"test/{empty_project_id}",
            ))
            run = OrchestrationRun(
                run_id=run_id,
                project_id="e2e-project",
                change_name=f"telemetry-dashboard-{suffix}",
                base_sha="a" * 40,
                current_stage=OrchestrationStage.COMPLETED,
                stop_outcome=OrchestrationStopOutcome.COMPLETED,
                is_active=False,
                created_at=now-timedelta(minutes=4),
                updated_at=now,
                stop_details={"resolved_human_gates": [{
                    "gate_id": "telemetry-scope",
                    "response": "approved",
                    "type": "governance",
                    "stage": "PROPOSING",
                }]},
            )
            uow.orchestration_runs.save(run)
            stages = [OrchestrationStage.EXPLORING, OrchestrationStage.PROPOSING,
                      OrchestrationStage.IMPLEMENTING, OrchestrationStage.VERIFYING,
                      OrchestrationStage.CODE_REVIEW, OrchestrationStage.PR1_PENDING,
                      OrchestrationStage.DOC_CLOSING, OrchestrationStage.COMPLETED]
            for stage in stages:
                uow.orchestration_stage_events.save(OrchestrationStageEvent(
                    run_id=run_id,
                    from_stage=stage,
                    to_stage=stage,
                    event_type="STAGE_INVOCATION_COMPLETED",
                    created_at=now,
                    evidence_references={"status": "COMPLETE"},
                ))
            for event_type, suffix_value in (("SRE_UNBLOCKER_ATTEMPTED", "attempted"), ("SRE_UNBLOCKER_RESOLVED", "resolved")):
                uow.orchestration_stage_events.save(OrchestrationStageEvent(
                    run_id=run_id, from_stage=OrchestrationStage.EXPLORING,
                    to_stage=OrchestrationStage.EXPLORING, event_type=event_type,
                    transition_key=f"telemetry-watchdog-{suffix}-{suffix_value}",
                    created_at=now, evidence_references={
                        "stage": "EXPLORING", "intervention_id": f"watchdog-{suffix}",
                        "status": "RESOLVED" if suffix_value == "resolved" else "ATTEMPTED",
                    }, actor="system:watchdog_autonomous",
                ))
            uow.orchestration_stage_events.save(OrchestrationStageEvent(
                run_id=run_id, from_stage=OrchestrationStage.IMPLEMENTING,
                to_stage=OrchestrationStage.IMPLEMENTING, event_type="STAGE_INVOCATION_STARTED",
                created_at=now-timedelta(minutes=3), evidence_references={"attempt_id":"telemetry-attempt"},
            ))
            uow.orchestration_stage_events.save(OrchestrationStageEvent(
                run_id=run_id, from_stage=OrchestrationStage.IMPLEMENTING,
                to_stage=OrchestrationStage.IMPLEMENTING, event_type="STAGE_INVOCATION_COMPLETED",
                created_at=now-timedelta(minutes=2), evidence_references={"attempt_id":"telemetry-attempt","status":"COMPLETE","duration_ms":90000},
            ))
            uow.orchestration_stage_events.save(OrchestrationStageEvent(
                run_id=run_id, from_stage=OrchestrationStage.PROPOSING,
                to_stage=OrchestrationStage.PROPOSING, event_type="HUMAN_GATE_WAIT_STARTED",
                created_at=now-timedelta(minutes=3), evidence_references={"gate_id":"telemetry-gate","gate":"proposal_authorization"},
            ))
            uow.orchestration_stage_events.save(OrchestrationStageEvent(
                run_id=run_id, from_stage=OrchestrationStage.PROPOSING,
                to_stage=OrchestrationStage.PROPOSING, event_type="HUMAN_GATE_WAIT_RESOLVED",
                created_at=now-timedelta(minutes=1), evidence_references={"gate_id":"telemetry-gate","gate":"proposal_authorization"},
            ))
            uow.orchestration_stage_events.save(OrchestrationStageEvent(
                run_id=run_id, from_stage=OrchestrationStage.COMPLETED,
                to_stage=OrchestrationStage.COMPLETED, event_type="RUN_COMPLETED", created_at=now,
            ))
            uow.flush()
            ExternalRunInterventionTelemetryService(uow).register(
                project_id="e2e-project", run_id=run_id, stage="IMPLEMENTING",
                idempotency_id=f"telemetry-external-{suffix}", actor="e2e-operator@example.com",
                reason="verified fixture intervention", action="repair dependency",
                evidence={
                    "result_run_id": run_id, "result_stage": "IMPLEMENTING",
                    "result_status": "SUCCESS", "reference": f"artifact://{suffix}",
                    "start_at": (now-timedelta(minutes=3)).isoformat(),
                    "end_at": (now-timedelta(minutes=2)).isoformat(),
                    "reference_run_id": "3fbbb8af-026b-40ca-a802-c78916e0da95",
                    "reference_pr": 866,
                },
            )
            for rescue_id, stage, start_offset, end_offset, reference_pr in (
                ("telemetry-reference-code-review", "CODE_REVIEW", 2, 1, 871),
                ("telemetry-reference-doc-closing", "DOC_CLOSING", 1, 0, 874),
            ):
                ExternalRunInterventionTelemetryService(uow).register(
                    project_id="e2e-project", run_id=run_id, stage=stage,
                    idempotency_id=f"{rescue_id}-{suffix}", actor="e2e-reference@example.com",
                    reason="reference rescue", action="repair dependency", evidence={
                        "result_run_id": run_id, "result_stage": stage, "result_status": "SUCCESS",
                        "start_at": (now-timedelta(minutes=start_offset)).isoformat(),
                        "end_at": (now-timedelta(minutes=end_offset)).isoformat(),
                        "reference_run_id": "3fbbb8af-026b-40ca-a802-c78916e0da95",
                        "reference_pr": reference_pr,
                        "reference_authorization": "a30c4fa7-9af1-4533-bccd-24b5f04aea25" if stage == "CODE_REVIEW" else None,
                    },
                )
            ExternalRunInterventionTelemetryService(uow).register(
                project_id="e2e-project", run_id=run_id, stage="PR1_PENDING",
                idempotency_id=f"telemetry-reference-incomplete-{suffix}", actor="e2e-reference@example.com",
                reason="reference rescue with incomplete timing", action="repair dependency", evidence={
                    "result_run_id": run_id, "result_stage": "PR1_PENDING", "result_status": "SUCCESS",
                    "start_at": (now-timedelta(minutes=1)).isoformat(),
                    "reference_run_id": "3fbbb8af-026b-40ca-a802-c78916e0da95",
                },
            )
            ExternalRunInterventionTelemetryService(uow).register(
                project_id="e2e-project", run_id=run_id, stage="VERIFYING",
                idempotency_id=f"telemetry-attempt-{suffix}", actor="e2e-operator@example.com",
                reason="insufficient evidence", action="inspect logs", evidence={},
            )
            uow.commit()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
