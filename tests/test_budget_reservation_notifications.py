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

from minime.db.models import BudgetReservationModel, ProjectModel
from minime.db.notifications import PROJECTION_CHANGED_CHANNEL
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.models import BudgetReservation, Project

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
async def test_reservation_notifications_are_commit_bound_material_and_scoped():
    assert DATABASE_URL
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id, reservation_id = f"reactive-{uuid4().hex}", uuid4().hex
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
            change_id="change", role="implementer", canonical_model_identity="model",
            reserved_amount_usd=Decimal("1.00"), status="reserved", pricing_snapshot_id="snapshot",
        )
        uow.budget_reservations.save(reservation)
        session.rollback()
        await _expect_none(received)

        uow.projects.save(Project(project_id=project_id, display_name="Reactive test", repository="test/reactive"))
        uow.budget_reservations.save(reservation)
        session.commit()
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert notification.channel == PROJECTION_CHANGED_CHANNEL
        assert json.loads(notification.payload) == {"project_id": project_id, "projection": "budget"}

        uow.budget_reservations.save(reservation)
        session.commit()
        await _expect_none(received)

        reservation.status = "consumed"
        reservation.consumed_amount_usd = Decimal("0.75")
        uow.budget_reservations.save(reservation)
        session.commit()
        notification = await asyncio.wait_for(received.get(), timeout=2)
        assert json.loads(notification.payload) == {"project_id": project_id, "projection": "budget"}
    finally:
        if session is not None:
            session.rollback()
            session.execute(delete(BudgetReservationModel).where(BudgetReservationModel.id == reservation_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
            session.commit()
            session.close()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await listener.close()
        engine.dispose()
