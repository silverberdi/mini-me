"""Private PostgreSQL fixture for the Change-scoped terminal history E2E."""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import JobStatus, OrchestrationStage, OrchestrationStopOutcome
from minime.domain.models import BudgetLedgerEntry, Job, OrchestrationRun, OrchestrationStageEvent, Project


PROJECT_ID = "req837-terminal-detail-project"
RUN_ID = "req837-terminal-detail-run"
JOB_ID = "req837-terminal-detail-job"


def _engine():
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url:
        raise RuntimeError("MINIME_TEST_DATABASE_URL is required")
    engine = create_engine(database_url, pool_pre_ping=True)
    with engine.connect() as connection:
        database_name = str(connection.execute(text("SELECT current_database()")).scalar_one())
    if not database_name.lower().endswith("_test"):
        engine.dispose()
        raise RuntimeError("Refusing to seed a non-test database")
    return engine


def cleanup(engine) -> None:
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM budget_ledger WHERE project_id = :project_id"), {"project_id": PROJECT_ID})
        connection.execute(text("DELETE FROM jobs WHERE id = :job_id"), {"job_id": JOB_ID})
        connection.execute(text("DELETE FROM orchestration_stage_events WHERE run_id = :run_id"), {"run_id": RUN_ID})
        connection.execute(text("DELETE FROM orchestration_runs WHERE id = :run_id"), {"run_id": RUN_ID})
        connection.execute(text("DELETE FROM projects WHERE id = :project_id"), {"project_id": PROJECT_ID})


def create(engine) -> None:
    cleanup(engine)
    now = datetime.now(UTC)
    with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as session:
        uow = PostgresPersistenceUnitOfWork(session)
        uow.projects.save(Project(
            project_id=PROJECT_ID,
            display_name="Request 837 terminal detail E2E",
            repository="test/request-837-terminal-detail",
        ))
        session.flush()
        run = OrchestrationRun(
            run_id=RUN_ID,
            project_id=PROJECT_ID,
            change_name="req-837-fixture",
            base_sha="a" * 40,
            current_stage=OrchestrationStage.COMPLETED,
            stop_outcome=OrchestrationStopOutcome.COMPLETED,
            is_active=False,
            created_at=now - timedelta(seconds=10),
            updated_at=now,
            stop_details={"job_ids": [JOB_ID]},
        )
        uow.orchestration_runs.save(run)
        uow.jobs.save(Job(
            job_id=JOB_ID, project_id=PROJECT_ID, change_name="req-837-fixture",
            status=JobStatus.COMPLETED, implementer_role="execution",
        ))
        session.flush()
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=RUN_ID,
            from_stage=OrchestrationStage.IMPLEMENTING,
            to_stage=OrchestrationStage.IMPLEMENTING,
            event_type="STAGE_INVOCATION_COMPLETED",
            created_at=now - timedelta(seconds=8),
            evidence_references={
                "stage": "IMPLEMENTING", "stage_duration_ms": 20_000,
                "attempt_id": "req837-attempt", "retry_count": 1,
            },
        ))
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=RUN_ID,
            from_stage=OrchestrationStage.IMPLEMENTING,
            to_stage=OrchestrationStage.IMPLEMENTING,
            event_type="SRE_UNBLOCKER_RESOLVED",
            created_at=now - timedelta(seconds=7),
            evidence_references={"stage": "IMPLEMENTING", "source": "watchdog"},
        ))
        for identity, model, tokens, amount in (
            ("req837-usage-a", "model-a", 100, "1.25"),
            ("req837-usage-b", "model-b", 100, "2.00"),
        ):
            uow.budget_ledger.save(BudgetLedgerEntry(
                project_id=PROJECT_ID, job_id=JOB_ID, change_id="req-837-fixture",
                provider="provider", role="execution", canonical_model_identity=model,
                total_tokens=tokens, amount_usd=Decimal(amount), entry_type="SETTLEMENT",
                usage_identity=identity,
            ))
        uow.commit()


if __name__ == "__main__":
    action = sys.argv[1]
    engine = _engine()
    try:
        if action == "create":
            create(engine)
        elif action == "cleanup":
            cleanup(engine)
        else:
            raise ValueError(f"Unknown action: {action}")
    finally:
        engine.dispose()
