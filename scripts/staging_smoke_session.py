#!/usr/bin/env python3
"""Scoped smoke session lifecycle for Staging LAN.

Creates only the session (and operator, if absent) needed for one smoke run,
and in `finally` deletes ONLY the exact IDs created by this execution — never
deleting pre-existing operators or their pre-existing sessions by email.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

from sqlalchemy import text

from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.db.session import DatabaseSessionManager
from minime.domain.models import AuthorizedOperator
from minime.services.auth_service import SessionManager


def run_with_scoped_smoke_session(
    database_url: str,
    callback: Callable[[str], Any],
    *,
    smoke_email: str = "staging-smoke@local.invalid",
) -> Any:
    """Execute `callback(raw_token)` and clean up only the IDs created by this run."""
    db_mgr = DatabaseSessionManager(database_url)
    session = db_mgr.sessionmaker()
    created_operator_id: str | None = None
    created_session_id: str | None = None
    try:
        uow = PostgresPersistenceUnitOfWork(session)
        existing_op = uow.authorized_operators.get_by_email(smoke_email)
        if existing_op is None:
            new_op_id = f"staging-smoke-{uuid4().hex[:12]}"
            uow.authorized_operators.save(
                AuthorizedOperator(
                    operator_id=new_op_id,
                    email=smoke_email,
                    display_name="Staging Smoke",
                    is_active=True,
                )
            )
            created_operator_id = new_op_id

        raw_token, auth_sess = SessionManager(uow).create_session(smoke_email, lifetime_seconds=60)
        created_session_id = getattr(auth_sess, "session_id", None) or getattr(auth_sess, "id", None)
        if not created_session_id:
            raise RuntimeError("SessionManager.create_session did not return a session ID.")
        uow.commit()
        return callback(raw_token)
    finally:
        try:
            session.rollback()
        except Exception:
            pass
        if created_session_id is not None:
            session.execute(
                text("DELETE FROM auth_sessions WHERE id = :sid"),
                {"sid": created_session_id},
            )
        if created_operator_id is not None:
            session.execute(
                text("DELETE FROM authorized_operators WHERE id = :oid"),
                {"oid": created_operator_id},
            )
        session.commit()
        session.close()
        db_mgr.close()
