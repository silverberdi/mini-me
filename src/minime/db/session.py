"""Database engine and session management for mini me."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from time import monotonic
from typing import Generator

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.exc import TimeoutError as SqlAlchemyTimeoutError
from sqlalchemy.orm import Session, sessionmaker

from minime.config import load_config
from minime.logging import get_logger

logger = get_logger("db.session")


@dataclass(frozen=True)
class SchemaInvariantResult:
    valid: bool
    revision: str | None = None
    missing_tables: tuple[str, ...] = field(default_factory=tuple)
    missing_columns: dict[str, tuple[str, ...]] = field(default_factory=dict)
    reason: str | None = None


EXPECTED_ALEMBIC_HEAD = "issue718_stage_budget_reservations"


def _log_pool_timeout(pool, *, source: str) -> None:
    logger.warning(
        "postgres.connection.timeout",
        extra={
            "db_pool_event": "timeout",
            "db_timeout_source": source,
            "pool_timeout_seconds": getattr(pool, "_timeout", None),
            "pool_checked_out": pool.checkedout(),
            "pool_size": pool.size(),
            "pool_overflow": pool.overflow(),
        },
    )


def verify_physical_schema_invariants(engine: Engine) -> SchemaInvariantResult:
    """Verify the physical PostgreSQL schema against SQLAlchemy metadata.

    This is inspection only: it never runs DDL or repairs a database.
    """
    from minime.db.models import Base

    expected_revision = EXPECTED_ALEMBIC_HEAD
    inspector = inspect(engine)

    tables = set(inspector.get_table_names())
    missing_tables = sorted(set(Base.metadata.tables) - tables)
    missing_columns: dict[str, tuple[str, ...]] = {}
    for table_name, table in Base.metadata.tables.items():
        if table_name in tables:
            actual = {column["name"] for column in inspector.get_columns(table_name)}
            missing = tuple(sorted(set(table.columns.keys()) - actual))
            if missing:
                missing_columns[table_name] = missing
    revision = None
    if "alembic_version" in tables:
        with engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    reason = None
    if revision != expected_revision:
        reason = f"Expected Alembic head {expected_revision}, found {revision or 'none'}."
    elif missing_tables or missing_columns:
        reason = "Physical schema is missing required tables or columns."
    return SchemaInvariantResult(
        not (reason or missing_tables or missing_columns),
        revision,
        tuple(missing_tables),
        missing_columns,
        reason,
    )


def validate_postgres_url(url: str) -> None:
    """Validate that the URL strictly uses the PostgreSQL dialect."""
    if not url.startswith(("postgresql://", "postgresql+")):
        raise ValueError(
            f"Invalid database dialect for URL '{url}'. "
            f"mini me exclusively supports PostgreSQL for operational persistence."
        )


def create_db_engine(database_url: str | None = None, echo: bool = False) -> Engine:
    """Create a SQLAlchemy engine configured for PostgreSQL."""
    if not database_url:
        config = load_config()
        database_url = config.database.resolve_url()

    validate_postgres_url(database_url)

    # Convert standard postgresql:// to postgresql+psycopg:// if no driver is specified
    if database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)

    engine = create_engine(
        database_url,
        echo=echo,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )

    _install_lifecycle_observers(engine)
    return engine


def _install_lifecycle_observers(engine: Engine) -> None:
    """Attach bounded, secret-free pool evidence to this engine instance."""
    pool = engine.pool

    @event.listens_for(pool, "checkout")
    def _checkout(_dbapi_connection, connection_record, _connection_proxy) -> None:
        connection_record.info["minime_checkout_started"] = monotonic()
        logger.info(
            "postgres.connection.checkout",
            extra={
                "db_pool_event": "checkout",
                "pool_checked_out": pool.checkedout(),
                "pool_size": pool.size(),
                "pool_overflow": pool.overflow(),
            },
        )

    @event.listens_for(pool, "checkin")
    def _checkin(_dbapi_connection, connection_record) -> None:
        started = connection_record.info.pop("minime_checkout_started", None)
        logger.info(
            "postgres.connection.checkin",
            extra={
                "db_pool_event": "checkin",
                "checkout_duration_ms": round((monotonic() - started) * 1000, 3)
                if isinstance(started, (int, float))
                else None,
                "pool_checked_out": pool.checkedout(),
                "pool_size": pool.size(),
                "pool_overflow": pool.overflow(),
            },
        )

    @event.listens_for(engine, "handle_error")
    def _pool_error(exception_context) -> None:
        if isinstance(exception_context.original_exception, SqlAlchemyTimeoutError):
            _log_pool_timeout(pool, source="engine_handle_error")


@event.listens_for(Session, "after_begin")
def _transaction_begin(session: Session, transaction, _connection) -> None:
    if transaction.parent is None:
        session.info["minime_transaction_started"] = monotonic()


@event.listens_for(Session, "after_commit")
def _transaction_commit(session: Session) -> None:
    session.info["minime_transaction_outcome"] = "commit"


@event.listens_for(Session, "after_rollback")
def _transaction_rollback(session: Session) -> None:
    session.info["minime_transaction_outcome"] = "rollback"


@event.listens_for(Session, "after_transaction_end")
def _transaction_end(session: Session, transaction) -> None:
    if transaction.parent is not None:
        return
    started = session.info.pop("minime_transaction_started", None)
    logger.info(
        "postgres.transaction.end",
        extra={
            "db_transaction_event": "end",
            "transaction_duration_ms": round((monotonic() - started) * 1000, 3)
            if isinstance(started, (int, float))
            else None,
            "transaction_outcome": session.info.pop("minime_transaction_outcome", "unknown"),
        },
    )


def observe_postgres_activity(engine: Engine) -> None:
    """Log aggregate PostgreSQL activity without SQL text, identities, or payloads."""
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT
                        count(*) FILTER (WHERE state = 'idle in transaction'),
                        coalesce(extract(epoch FROM max(now() - xact_start)) * 1000, 0),
                        count(*) FILTER (WHERE state = 'active'),
                        count(*) FILTER (WHERE wait_event IS NOT NULL)
                    FROM pg_stat_activity
                    WHERE datname = current_database() AND pid <> pg_backend_pid()
                    """
                )
            ).one()
        logger.info(
            "postgres.activity.snapshot",
            extra={
                "idle_in_transaction_count": int(row[0] or 0),
                "oldest_transaction_ms": round(float(row[1] or 0), 3),
                "active_connection_count": int(row[2] or 0),
                "wait_event_count": int(row[3] or 0),
            },
        )
    except Exception:
        logger.debug("PostgreSQL activity snapshot unavailable", exc_info=True)


class DatabaseSessionManager:
    """Manages database sessions and engine lifecycle."""

    def __init__(self, database_url: str | None = None):
        self._engine: Engine | None = None
        self._sessionmaker: sessionmaker[Session] | None = None
        self._database_url = database_url

    def initialize(self) -> None:
        if self._engine is None:
            self._engine = create_db_engine(self._database_url)
            self._sessionmaker = sessionmaker(
                bind=self._engine,
                autocommit=False,
                autoflush=False,
                expire_on_commit=False,
            )

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            self.initialize()
        assert self._engine is not None
        return self._engine

    @property
    def sessionmaker(self) -> sessionmaker[Session]:
        if self._sessionmaker is None:
            self.initialize()
        assert self._sessionmaker is not None
        return self._sessionmaker

    @contextmanager
    def session(self) -> Generator[Session, None, None]:
        sess = self.sessionmaker()
        try:
            yield sess
            sess.info["minime_transaction_outcome"] = "commit"
            sess.commit()
        except Exception as exc:
            if isinstance(exc, SqlAlchemyTimeoutError):
                _log_pool_timeout(self.engine.pool, source="session_acquisition")
            sess.info["minime_transaction_outcome"] = "rollback"
            sess.rollback()
            raise
        finally:
            sess.close()

    def check_health(self) -> tuple[bool, str]:
        """Check PostgreSQL database connectivity."""
        try:
            with self.session() as s:
                result = s.execute(text("SELECT 1")).scalar()
            if result != 1:
                return False, f"Unexpected health check response: {result}"
            # Run the diagnostic after the health transaction has committed and
            # returned its connection. This must not consume a second checkout
            # while the health probe still owns the first one.
            observe_postgres_activity(self.engine)
            return True, "PostgreSQL connected and healthy"
        except Exception as e:
            return False, f"Database connection error: {e}"

    def close(self) -> None:
        if self._engine is not None:
            self._engine.dispose()
            self._engine = None
            self._sessionmaker = None


# Default global instance
db_manager = DatabaseSessionManager()
