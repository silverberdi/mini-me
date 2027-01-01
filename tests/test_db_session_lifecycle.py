from __future__ import annotations

import logging

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import TimeoutError as SqlAlchemyTimeoutError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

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


def test_health_check_releases_health_connection_before_activity_snapshot(monkeypatch, caplog):
    engine = create_engine("sqlite://", poolclass=QueuePool, pool_size=1, max_overflow=0)
    manager = DatabaseSessionManager("postgresql://redacted@localhost/minime_test")
    manager._engine = engine
    manager._sessionmaker = sessionmaker(bind=engine)
    _events: list[str] = []
    event.listen(engine.pool, "checkout", lambda *_: _events.append("checkout"))
    event.listen(engine.pool, "checkin", lambda *_: _events.append("checkin"))
    monkeypatch.setattr(
        "minime.db.session.observe_postgres_activity",
        lambda _engine: _events.append("activity"),
    )

    with caplog.at_level(logging.INFO, logger="minime.db.session"):
        healthy, _ = manager.check_health()

    assert healthy is True
    assert _events.index("checkin") < _events.index("activity")
    assert not any(record.message == "postgres.connection.timeout" for record in caplog.records)


def test_queue_pool_acquisition_timeout_is_logged_without_connection_details(caplog):
    engine = create_engine(
        "sqlite://",
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.01,
    )
    manager = DatabaseSessionManager("postgresql://redacted@localhost/minime_test")
    manager._engine = engine
    manager._sessionmaker = sessionmaker(bind=engine)
    held = engine.connect()
    try:
        with caplog.at_level(logging.WARNING, logger="minime.db.session"):
            try:
                with manager.session() as session:
                    session.execute(text("select 1"))
            except SqlAlchemyTimeoutError:
                pass
            else:
                raise AssertionError("expected QueuePool acquisition timeout")

        record = next(record for record in caplog.records if record.message == "postgres.connection.timeout")
        assert record.db_timeout_source == "session_acquisition"
        assert record.pool_checked_out == 1
        assert "redacted" not in record.getMessage()
        assert "sqlite" not in record.getMessage()
    finally:
        held.close()
        engine.dispose()


def test_external_wait_observer_is_bounded_and_reports_outcome(caplog):
    from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator

    class Pool:
        def checkedout(self):
            return 0

        def size(self):
            return 10

        def overflow(self):
            return 0

    class Bind:
        pool = Pool()

    class Session:
        def get_bind(self):
            return Bind()

    class Uow:
        session = Session()

        def renew_claim_heartbeat_isolated(self, *_args):
            return True

    async def operation():
        return "done"

    import asyncio

    with caplog.at_level(logging.INFO, logger="minime.services.orchestration_coordinator"):
        result = asyncio.run(
            NativeOrchestrationCoordinator(
                uow_factory=lambda: Uow(),
                github_adapter=None,
                worktree_manager=None,
                agent_runner=None,
            )._run_claimed(Uow(), object(), operation)
        )

    assert result == "done"
    start = next(record for record in caplog.records if record.message == "postgres.external_wait.start")
    end = next(record for record in caplog.records if record.message == "postgres.external_wait.end")
    assert start.pool_checked_out == 0
    assert end.external_wait_outcome == "completed"
    assert end.external_wait_duration_ms >= 0
    assert "postgresql" not in end.getMessage()
