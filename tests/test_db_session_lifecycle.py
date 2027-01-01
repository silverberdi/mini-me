from __future__ import annotations

import logging

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from minime.db.session import DatabaseSessionManager, observe_postgres_activity


def test_session_context_logs_outcome_and_closes_without_payload(caplog):
    manager = DatabaseSessionManager("postgresql://redacted@localhost/minime_test")
    engine = create_engine("sqlite://")
    manager._sessionmaker = sessionmaker(bind=engine)

    with caplog.at_level(logging.INFO, logger="minime.db.session"):
        with manager.session() as session:
            session.execute(text("select 1"))

    transaction_log = next(record for record in caplog.records if record.message == "postgres.transaction.end")
    assert transaction_log.transaction_outcome == "commit"
    assert transaction_log.transaction_duration_ms >= 0
    assert "redacted" not in transaction_log.getMessage()


def test_session_context_rolls_back_and_closes_on_failure(caplog):
    manager = DatabaseSessionManager("postgresql://redacted@localhost/minime_test")
    engine = create_engine("sqlite://")
    manager._sessionmaker = sessionmaker(bind=engine)

    with caplog.at_level(logging.INFO, logger="minime.db.session"):
        try:
            with manager.session() as session:
                session.execute(text("select 1"))
                raise RuntimeError("synthetic transaction failure")
        except RuntimeError:
            pass
        else:
            raise AssertionError("expected synthetic transaction failure")

    transaction_log = next(record for record in caplog.records if record.message == "postgres.transaction.end")
    assert transaction_log.transaction_outcome == "rollback"


def test_direct_commit_and_rollback_report_outcome(caplog):
    engine = create_engine("sqlite://")
    session = sessionmaker(bind=engine)()
    try:
        with caplog.at_level(logging.INFO, logger="minime.db.session"):
            session.execute(text("select 1"))
            session.commit()
            session.execute(text("select 1"))
            session.rollback()

        outcomes = [
            record.transaction_outcome
            for record in caplog.records
            if record.message == "postgres.transaction.end"
        ]
        assert outcomes[-2:] == ["commit", "rollback"]
    finally:
        session.close()


def test_activity_snapshot_is_aggregate_and_does_not_leak_connection_details(caplog):
    class Result:
        def one(self):
            return (0, 0, 1, 0)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, _statement):
            return Result()

    class Engine:
        def connect(self):
            return Connection()

    with caplog.at_level(logging.INFO, logger="minime.db.session"):
        observe_postgres_activity(Engine())

    record = next(record for record in caplog.records if record.message == "postgres.activity.snapshot")
    assert record.idle_in_transaction_count == 0
    assert record.active_connection_count == 1
    assert "postgresql" not in record.getMessage()
