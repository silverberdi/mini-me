from __future__ import annotations

import asyncio
import json
import os
from contextlib import suppress
from decimal import Decimal
from uuid import uuid4

import pytest
from psycopg import AsyncConnection
from sqlalchemy import create_engine, delete, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from minime.db.models import (
    BudgetLedgerModel,
    BudgetReservationModel,
    JobModel,
    OpenRouterPricingSnapshotModel,
    OrchestrationRunModel,
    ProjectModel,
    WatchdogDiagnosisModel,
)
from minime.db.notifications import PROJECTION_CHANGED_CHANNEL
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import OrchestrationStage
from minime.domain.models import (
    BudgetLedgerEntry,
    BudgetReservation,
    Job,
    OpenRouterPricingSnapshot,
    OrchestrationRun,
    Project,
)

DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="MINIME_TEST_DATABASE_URL must point to a disposable migrated PostgreSQL database",
)


async def _collect(connection: AsyncConnection, queue: asyncio.Queue) -> None:
    async for notification in connection.notifies():
        await queue.put(notification)


async def _expect_none(queue: asyncio.Queue) -> None:
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(queue.get(), timeout=0.15)


@pytest.mark.asyncio
async def test_project_catalog_notifications_are_commit_bound_material_and_scoped():
    assert DATABASE_URL
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"reactive-project-{uuid4().hex}"
    listener_url = make_url(DATABASE_URL).set(drivername="postgresql").render_as_string(hide_password=False)
    listener = await AsyncConnection.connect(listener_url, autocommit=True)
    await listener.execute(f"LISTEN {PROJECTION_CHANGED_CHANNEL}")
    received: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(_collect(listener, received))
    session = None
    try:
        with engine.connect() as connection:
            assert "test" in connection.execute(text("select current_database()")).scalar_one().lower()
        session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
        uow = PostgresPersistenceUnitOfWork(session)
        project = Project(project_id=project_id, display_name="Project notification", repository="test/project")
        uow.projects.save(project)
        session.rollback()
        await _expect_none(received)

        uow.projects.save(project)
        session.commit()
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert json.loads(notification.payload) == {"project_id": project_id, "projection": "projects"}

        unchanged = uow.projects.get_by_id(project_id)
        assert unchanged is not None
        uow.projects.save(unchanged)
        session.commit()
        await _expect_none(received)

        changed = uow.projects.get_by_id(project_id)
        assert changed is not None
        changed.display_name = "Project renamed"
        uow.projects.save(changed)
        session.rollback()
        await _expect_none(received)

        changed = uow.projects.get_by_id(project_id)
        assert changed is not None
        changed.display_name = "Project renamed"
        uow.projects.save(changed)
        session.commit()
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert json.loads(notification.payload) == {"project_id": project_id, "projection": "projects"}
    finally:
        if session is not None:
            session.rollback()
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
            session.commit()
            session.close()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await listener.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_reservation_notifications_are_commit_bound_material_and_scoped():
    assert DATABASE_URL
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id, job_id, reservation_id, snapshot_id, ledger_id = (
        f"reactive-{uuid4().hex}", uuid4().hex, uuid4().hex, uuid4().hex, uuid4().hex
    )
    listener_url = make_url(DATABASE_URL).set(drivername="postgresql").render_as_string(hide_password=False)
    listener = await AsyncConnection.connect(listener_url, autocommit=True)
    await listener.execute(f"LISTEN {PROJECTION_CHANGED_CHANNEL}")
    received: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(_collect(listener, received))
    session = None
    try:
        with engine.connect() as connection:
            assert "test" in connection.execute(text("select current_database()")).scalar_one().lower(), "Refusing to write outside a test database"
        session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
        uow = PostgresPersistenceUnitOfWork(session)
        uow.projects.save(Project(project_id=project_id, display_name="Reactive test", repository="test/reactive"))
        reservation = BudgetReservation(
            reservation_id=reservation_id, project_id=project_id, job_id="job",
        run_id=f"run-{uuid4().hex}", change_id="change", role="implementer", canonical_model_identity="model",
            reserved_amount_usd=Decimal("1.00"), status="reserved", pricing_snapshot_id="snapshot",
        )
        uow.budget_reservations.save(reservation)
        session.rollback()
        await _expect_none(received)

        uow.projects.save(Project(project_id=project_id, display_name="Reactive test", repository="test/reactive"))
        session.flush()
        uow.jobs.save(Job(job_id=job_id, project_id=project_id, change_name="change", implementer_role="implementer"))
        uow.pricing_snapshots.save(OpenRouterPricingSnapshot(
            snapshot_id=snapshot_id,
            canonical_model_identity="model",
            routed_model_identity="model",
            prompt_price_per_token=Decimal("0.000001"),
            output_price_per_token=Decimal("0.000001"),
        ))
        session.flush()
        reservation.job_id = job_id
        reservation.pricing_snapshot_id = snapshot_id
        uow.budget_reservations.save(reservation)
        session.commit()
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert notification.channel == PROJECTION_CHANGED_CHANNEL
        assert json.loads(notification.payload) == {"project_id": project_id, "projection": "projects"}
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert json.loads(notification.payload) == {
            "project_id": project_id,
            "projection": "budget",
            "run_id": reservation.run_id,
            "reservation_id": reservation_id,
        }

        uow.budget_reservations.save(reservation)
        session.commit()
        await _expect_none(received)

        uow.budget_ledger.save(BudgetLedgerEntry(
            entry_id=ledger_id,
            project_id=project_id,
            job_id=job_id,
            change_id="change",
            reservation_id=reservation_id,
            role="implementer",
            canonical_model_identity="model",
            amount_usd=Decimal("0.75"),
            entry_type="settlement",
        ))
        session.commit()
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert json.loads(notification.payload) == {
            "project_id": project_id,
            "projection": "budget",
            "reservation_id": reservation_id,
        }

        reservation.status = "consumed"
        reservation.consumed_amount_usd = Decimal("0.75")
        uow.budget_reservations.save(reservation)
        session.commit()
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert json.loads(notification.payload) == {
            "project_id": project_id,
            "projection": "budget",
            "run_id": reservation.run_id,
            "reservation_id": reservation_id,
        }
    finally:
        if session is not None:
            session.rollback()
            session.execute(delete(BudgetReservationModel).where(BudgetReservationModel.id == reservation_id))
            session.execute(delete(BudgetLedgerModel).where(BudgetLedgerModel.id == ledger_id))
            session.execute(delete(JobModel).where(JobModel.id == job_id))
            session.execute(delete(OpenRouterPricingSnapshotModel).where(OpenRouterPricingSnapshotModel.id == snapshot_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
            session.commit()
            session.close()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await listener.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_watchdog_projection_notifications_are_commit_bound_and_noop_suppressed():
    assert DATABASE_URL
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id, run_id = f"reactive-watchdog-{uuid4().hex}", uuid4().hex
    listener_url = make_url(DATABASE_URL).set(drivername="postgresql").render_as_string(hide_password=False)
    listener = await AsyncConnection.connect(listener_url, autocommit=True)
    await listener.execute(f"LISTEN {PROJECTION_CHANGED_CHANNEL}")
    received: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(_collect(listener, received))
    session = None
    try:
        session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
        uow = PostgresPersistenceUnitOfWork(session)
        values = {
            "project_id": project_id,
            "run_id": run_id,
            "change_name": "issue-731-watchdog-test",
            "stage": "IMPLEMENTING",
            "candidate_generation": 1,
            "status": "observed",
            "root_cause": "reactive-e2e",
            "affected_component": "Mejora Continua",
            "summary": "Watchdog projection payload",
            "improvement_suggestion": "Refresh the feed after commit.",
            "evidence": {"source": "isolated-e2e"},
        }
        uow.projects.save(Project(project_id=project_id, display_name="Watchdog test", repository="test/watchdog"))
        session.flush()
        uow.orchestration_runs.save(OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name=values["change_name"],
            base_sha="test-base",
            current_stage=OrchestrationStage.ADMITTED,
            resumable_stage=OrchestrationStage.ADMITTED,
            is_active=True,
        ))
        session.flush()
        uow.watchdog.save_diagnosis(values)
        session.rollback()
        await _expect_none(received)

        uow.projects.save(Project(project_id=project_id, display_name="Watchdog test", repository="test/watchdog"))
        session.flush()
        uow.orchestration_runs.save(OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name=values["change_name"],
            base_sha="test-base",
            current_stage=OrchestrationStage.ADMITTED,
            resumable_stage=OrchestrationStage.ADMITTED,
            is_active=True,
        ))
        session.flush()
        uow.watchdog.save_diagnosis(values)
        session.commit()
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert json.loads(notification.payload) == {"project_id": project_id, "projection": "projects"}
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert json.loads(notification.payload) == {"project_id": project_id, "projection": "improvement"}

        uow.watchdog.save_diagnosis(values)
        session.commit()
        await _expect_none(received)

        updated = {**values, "summary": "Updated Watchdog projection payload"}
        uow.watchdog.save_diagnosis(updated)
        session.commit()
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert json.loads(notification.payload) == {"project_id": project_id, "projection": "improvement"}
    finally:
        if session is not None:
            session.rollback()
            session.execute(delete(WatchdogDiagnosisModel).where(WatchdogDiagnosisModel.project_id == project_id))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
            session.commit()
            session.close()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await listener.close()
        engine.dispose()
