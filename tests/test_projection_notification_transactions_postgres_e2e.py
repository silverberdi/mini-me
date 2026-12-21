"""PostgreSQL transaction behavior for application-wide projection invalidations."""

from __future__ import annotations

import os
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from minime.db.notifications import PROJECTION_CHANGED_CHANNEL
from minime.db.repository import (
    PostgresOperationalNoticeRepository,
    PostgresOperatorNotificationPreferenceRepository,
)

DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="MINIME_TEST_DATABASE_URL must point to the isolated PostgreSQL test database",
)


def _listener_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _next_notification(listener: psycopg.Connection, timeout: float = 0.2):
    return next(listener.notifies(timeout=timeout, stop_after=1), None)


def test_projection_notifications_follow_commit_and_suppress_rollback_and_noop():
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    with engine.connect() as connection:
        database_name = str(connection.execute(text("SELECT current_database()")).scalar_one())
    if not database_name.lower().endswith("_test"):
        engine.dispose()
        raise RuntimeError("Refusing to test projection notifications on a non-test database")

    operator_id = f"projection-e2e-{uuid4().hex}@example.test"
    notice_key = f"projection-e2e:{uuid4().hex}"
    with psycopg.connect(_listener_url(DATABASE_URL), autocommit=True) as listener:
        listener.execute(f"LISTEN {PROJECTION_CHANGED_CHANNEL}")
        try:
            with Session(engine) as session:
                preferences = PostgresOperatorNotificationPreferenceRepository(session)
                preferences.upsert(
                    operator_id,
                    external_delivery_enabled=True,
                    human_required=True,
                    terminal_outcomes=True,
                    stage_transitions=True,
                )
                session.rollback()
            assert _next_notification(listener) is None

            with Session(engine) as session:
                preferences = PostgresOperatorNotificationPreferenceRepository(session)
                preferences.upsert(
                    operator_id,
                    external_delivery_enabled=False,
                    human_required=True,
                    terminal_outcomes=True,
                    stage_transitions=True,
                )
                session.commit()
            notification = _next_notification(listener)
            assert notification is not None
            assert notification.payload == (
                '{"project_id":null,"projection":"operator_notifications",'
                f'"entity_id":"{operator_id}"' + "}"
            )

            with Session(engine) as session:
                PostgresOperatorNotificationPreferenceRepository(session).upsert(
                    operator_id,
                    external_delivery_enabled=False,
                    human_required=True,
                    terminal_outcomes=True,
                    stage_transitions=True,
                )
                session.commit()
            assert _next_notification(listener) is None

            with Session(engine) as session:
                notices = PostgresOperationalNoticeRepository(session)
                _, created = notices.create_idempotent(
                    dedupe_key=notice_key,
                    notice_type="run_completed",
                    project_id="projection-e2e",
                    title="Projection transaction test",
                    message="Test notice",
                    status="completed",
                )
                assert created
                session.rollback()
            assert _next_notification(listener) is None

            with Session(engine) as session:
                notices = PostgresOperationalNoticeRepository(session)
                _, created = notices.create_idempotent(
                    dedupe_key=notice_key,
                    notice_type="run_completed",
                    project_id="projection-e2e",
                    title="Projection transaction test",
                    message="Test notice",
                    status="completed",
                )
                assert created
                session.commit()
            notification = _next_notification(listener)
            assert notification is not None
            assert notification.payload.startswith(
                '{"project_id":null,"projection":"notices","entity_id":"notice-'
            )

            with Session(engine) as session:
                _, created = PostgresOperationalNoticeRepository(session).create_idempotent(
                    dedupe_key=notice_key,
                    notice_type="run_completed",
                    project_id="projection-e2e",
                    title="Projection transaction test",
                    message="Test notice",
                    status="completed",
                )
                assert not created
                session.commit()
            assert _next_notification(listener) is None
        finally:
            with Session(engine) as session:
                session.execute(
                    text("DELETE FROM operator_notification_preferences WHERE operator_id = :operator_id"),
                    {"operator_id": operator_id},
                )
                session.execute(
                    text("DELETE FROM operational_notices WHERE dedupe_key = :dedupe_key"),
                    {"dedupe_key": notice_key},
                )
                session.commit()
            engine.dispose()
