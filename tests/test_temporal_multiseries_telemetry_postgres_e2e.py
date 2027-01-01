"""PostgreSQL-backed API proof for contract-complete temporal Run evidence."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from minime.api.app import app, get_current_operator, get_uow
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import OrchestrationStage, OrchestrationStopOutcome
from minime.domain.models import (
    AuthorizedOperator,
    OrchestrationRun,
    OrchestrationStageEvent,
    Project,
)

DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="MINIME_TEST_DATABASE_URL must point to a disposable migrated PostgreSQL database")


def test_postgres_api_projects_three_temporal_measures_and_human_gate_wait():
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id, run_id = f"telemetry-{uuid4().hex}", f"run-{uuid4().hex}"
    empty_project_id = f"telemetry-empty-{uuid4().hex}"
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    verified_test_database = False
    try:
        with engine.connect() as connection:
            database_name = connection.execute(text("select current_database()")).scalar_one()
            assert "test" in database_name.lower(), "Refusing to write outside a test database"
            verified_test_database = True
        with factory() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            now = datetime.now(UTC)
            run = OrchestrationRun(
                run_id=run_id, project_id=project_id, change_name="telemetry-postgres-e2e",
                base_sha="a" * 40, current_stage=OrchestrationStage.COMPLETED,
                stop_outcome=OrchestrationStopOutcome.COMPLETED, is_active=False,
                created_at=now-timedelta(minutes=3), updated_at=now,
                stop_details={"resolved_human_gates": []},
            )
            uow.projects.save(Project(project_id=project_id, display_name="Temporal E2E", repository="test/temporal"))
            uow.projects.save(Project(project_id=empty_project_id, display_name="Temporal empty E2E", repository="test/temporal-empty"))
            uow.orchestration_runs.save(run)
            events = [
                OrchestrationStageEvent(run_id=run_id, from_stage=OrchestrationStage.IMPLEMENTING, to_stage=OrchestrationStage.IMPLEMENTING, event_type="STAGE_INVOCATION_STARTED", evidence_references={"attempt_id":"attempt-1","started_at":(now-timedelta(minutes=2)).isoformat()}),
                OrchestrationStageEvent(run_id=run_id, from_stage=OrchestrationStage.IMPLEMENTING, to_stage=OrchestrationStage.IMPLEMENTING, event_type="STAGE_INVOCATION_COMPLETED", evidence_references={"attempt_id":"attempt-1","status":"COMPLETE","duration_ms":90000}),
                OrchestrationStageEvent(run_id=run_id, from_stage=OrchestrationStage.PROPOSING, to_stage=OrchestrationStage.PROPOSING, event_type="HUMAN_GATE_WAIT_STARTED", created_at=now-timedelta(minutes=2), evidence_references={"gate_id":"gate-1","gate":"proposal_authorization"}),
                OrchestrationStageEvent(run_id=run_id, from_stage=OrchestrationStage.PROPOSING, to_stage=OrchestrationStage.PROPOSING, event_type="HUMAN_GATE_WAIT_RESOLVED", created_at=now-timedelta(minutes=1), evidence_references={"gate_id":"gate-1","gate":"proposal_authorization"}),
                OrchestrationStageEvent(run_id=run_id, from_stage=OrchestrationStage.COMPLETED, to_stage=OrchestrationStage.COMPLETED, event_type="RUN_COMPLETED", created_at=now),
            ]
            for event in events:
                uow.orchestration_stage_events.save(event)
            uow.commit()
            app.dependency_overrides[get_uow] = lambda: uow
            app.dependency_overrides[get_current_operator] = lambda: AuthorizedOperator(email="temporal-e2e@example.test", display_name="Temporal E2E")
            try:
                response = TestClient(app).get("/api/v1/dashboard/telemetry?window_days=30")
            finally:
                app.dependency_overrides.clear()
            assert response.status_code == 200, response.text
            payload = response.json()["time"]
            assert "ayudas externas no registradas" in payload["coverage_limitations"][0]
            measures = {series["measure_id"] for series in payload["series"] if series.get("project_id") == project_id}
            assert measures == {"effective_work", "total_elapsed", "observed_wait", "external_rescue_wait"}
            wait_series = next(series for series in payload["series"] if series.get("project_id") == project_id and series["measure_id"] == "observed_wait")
            assert wait_series["points"][0]["value"] == pytest.approx(1.0)
            assert wait_series["points"][0]["source_coverage"] == "internal_run_linked_only"
            empty_series = next(series for series in payload["series"] if series.get("project_id") == empty_project_id)
            assert empty_series["no_data"] is True
            assert empty_series["points"] == []
    finally:
        if verified_test_database:
            with engine.begin() as connection:
                connection.execute(text("DELETE FROM orchestration_stage_events WHERE run_id = :run_id"), {"run_id": run_id})
                connection.execute(text("DELETE FROM orchestration_runs WHERE id = :run_id"), {"run_id": run_id})
                connection.execute(text("DELETE FROM projects WHERE id = :project_id"), {"project_id": project_id})
                connection.execute(text("DELETE FROM projects WHERE id = :project_id"), {"project_id": empty_project_id})
        engine.dispose()
