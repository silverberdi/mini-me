"""Create isolated PostgreSQL rows for live invocation progress browser E2E."""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import HumanGate, OrchestrationStage, OrchestrationStopOutcome
from minime.domain.models import OrchestrationRun, OrchestrationStageEvent, Project, ProjectAgentProfile

PROJECT_ID = "e2e-live-invocation-project"
ACTIVE_RUN_ID = "e2e-live-invocation-run"
GATE_RUN_ID = "e2e-live-invocation-gate-run"
TERMINAL_RUN_ID = "e2e-live-invocation-terminal-run"


def _engine():
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url:
        raise RuntimeError("MINIME_TEST_DATABASE_URL is required")
    engine = create_engine(database_url, pool_pre_ping=True)
    with engine.connect() as connection:
        database_name = str(connection.execute(text("SELECT current_database()")).scalar_one())
    if "test" not in database_name.lower():
        engine.dispose()
        raise RuntimeError("Refusing to seed a non-test database")
    return engine


def cleanup(engine) -> None:
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM orchestration_stage_events WHERE run_id IN (:active, :gate, :terminal)"), {
            "active": ACTIVE_RUN_ID, "gate": GATE_RUN_ID, "terminal": TERMINAL_RUN_ID,
        })
        connection.execute(text("DELETE FROM orchestration_runs WHERE id IN (:active, :gate, :terminal)"), {
            "active": ACTIVE_RUN_ID, "gate": GATE_RUN_ID, "terminal": TERMINAL_RUN_ID,
        })
        connection.execute(text("DELETE FROM projects WHERE id = :project_id"), {"project_id": PROJECT_ID})


def create(engine) -> None:
    cleanup(engine)
    with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as session:
        uow = PostgresPersistenceUnitOfWork(session)
        profiles = {
            role: ProjectAgentProfile(agent_id="codex", model_id="gpt-5.6-luna", effort="medium").model_dump()
            for role in ("thinking", "execution", "independent_review", "fallback")
        }
        uow.projects.save(Project(
            project_id=PROJECT_ID,
            display_name="Live Invocation Progress E2E",
            repository="test/live-invocation-progress",
            agent_profiles=profiles,
        ))
        active = OrchestrationRun(
            run_id=ACTIVE_RUN_ID,
            project_id=PROJECT_ID,
            change_name="live-invocation-progress-e2e",
            base_sha="a" * 40,
            current_stage=OrchestrationStage.IMPLEMENTING,
            is_active=True,
        )
        gated = OrchestrationRun(
            run_id=GATE_RUN_ID,
            project_id=PROJECT_ID,
            change_name="live-invocation-progress-gate-e2e",
            base_sha="b" * 40,
            current_stage=OrchestrationStage.PROPOSING,
            human_gate=HumanGate.NEEDS_HUMAN,
            stop_outcome=OrchestrationStopOutcome.NEEDS_HUMAN,
            is_active=True,
            stop_details={"human_payload": {"stage": "PROPOSING", "question": "Awaiting operator."}},
        )
        terminal = OrchestrationRun(
            run_id=TERMINAL_RUN_ID,
            project_id=PROJECT_ID,
            change_name="live-invocation-progress-terminal-e2e",
            base_sha="c" * 40,
            current_stage=OrchestrationStage.COMPLETED,
            stop_outcome=OrchestrationStopOutcome.COMPLETED,
            is_active=False,
        )
        for run in (active, gated, terminal):
            uow.orchestration_runs.save(run)
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=ACTIVE_RUN_ID,
            from_stage=OrchestrationStage.IMPLEMENTING,
            to_stage=OrchestrationStage.IMPLEMENTING,
            event_type="STAGE_INVOCATION_STARTED",
            evidence_references={
                "attempt_id": "e2e-live-attempt",
                "started_at": (datetime.now(UTC) - timedelta(seconds=96)).isoformat(),
                "execution_role": "execution",
                "provider_id": "openai",
                "model_id": "gpt-5.6-luna",
            },
        ))
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=ACTIVE_RUN_ID,
            from_stage=OrchestrationStage.IMPLEMENTING,
            to_stage=OrchestrationStage.IMPLEMENTING,
            event_type="WATCHDOG_WORKTREE_REMEDIATED",
            evidence_references={"stage": "APPLY", "remediated": True, "recovery_count": 1},
        ))
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=GATE_RUN_ID,
            from_stage=OrchestrationStage.PROPOSING,
            to_stage=OrchestrationStage.PROPOSING,
            event_type="STAGE_INVOCATION_STARTED",
            evidence_references={"attempt_id": "e2e-gate-attempt", "started_at": datetime.now(UTC).isoformat()},
        ))
        uow.orchestration_stage_events.save(OrchestrationStageEvent(
            run_id=TERMINAL_RUN_ID,
            from_stage=OrchestrationStage.COMPLETED,
            to_stage=OrchestrationStage.COMPLETED,
            event_type="STAGE_INVOCATION_STARTED",
            evidence_references={"attempt_id": "e2e-terminal-attempt", "started_at": datetime.now(UTC).isoformat()},
        ))
        uow.commit()


if __name__ == "__main__":
    engine = _engine()
    try:
        action = sys.argv[1]
        if action == "create":
            create(engine)
        elif action == "cleanup":
            cleanup(engine)
        else:
            raise ValueError(f"Unknown action: {action}")
    finally:
        engine.dispose()
