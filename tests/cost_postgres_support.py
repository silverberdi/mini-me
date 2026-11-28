"""Small isolated PostgreSQL harness for the cost-settlement Change tests."""

from __future__ import annotations

import os
from contextlib import contextmanager
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.db.session import validate_postgres_url
from minime.domain.models import Job, Project


def _test_database_url() -> str:
    url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not url:
        pytest.skip("MINIME_TEST_DATABASE_URL is required for PostgreSQL cost E2E")
    validate_postgres_url(url)
    parsed = urlsplit(url)
    database_name = (parsed.path or "").lstrip("/").casefold()
    if "test" not in database_name:
        raise RuntimeError("MINIME_TEST_DATABASE_URL must target an isolated test database")
    return url


@contextmanager
def postgres_cost_context():
    """Yield a real PostgreSQL UoW and clean only the rows created by the test."""
    engine = create_engine(_test_database_url(), pool_pre_ping=True)
    project_id = f"cost-e2e-{uuid4().hex}"
    job_id = f"job-{uuid4().hex}"
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with session_factory() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(project_id=project_id, display_name="Cost settlement E2E", repository="test/cost")
            )
            uow.jobs.save(
                Job(job_id=job_id, project_id=project_id, change_name="cost-e2e", implementer_role="codex")
            )
            uow.commit()
            yield session, uow, project_id, job_id
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "DELETE FROM budget_ledger WHERE project_id = %(project_id)s",
                {"project_id": project_id},
            )
            connection.exec_driver_sql(
                "DELETE FROM jobs WHERE id = %(job_id)s", {"job_id": job_id}
            )
            connection.exec_driver_sql(
                "DELETE FROM projects WHERE id = %(project_id)s", {"project_id": project_id}
            )
        engine.dispose()
