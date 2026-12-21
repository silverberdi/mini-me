"""Separate-process PostgreSQL writer for the application-wide reactivity E2E."""

from __future__ import annotations

import json
import os
import sys
from types import SimpleNamespace

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from minime.db.models import MCPConnectionModel
from minime.db.repository import (
    PostgresOperationalNoticeRepository,
    PostgresOperatorNotificationPreferenceRepository,
    PostgresPersistenceUnitOfWork,
)
from minime.domain.models import AuthorizedOperator, Project
from minime.mcp.service import MCPConnectionService
from minime.services.auth_service import SessionManager
from minime.services.provider_registry import CustomModelRequest


def main() -> None:
    database_url = os.environ.get("MINIME_DATABASE_URL")
    if not database_url:
        raise RuntimeError("MINIME_DATABASE_URL is required")
    engine = create_engine(database_url, pool_pre_ping=True)
    with engine.connect() as connection:
        database_name = str(connection.execute(text("SELECT current_database()")).scalar_one())
    if "test" not in database_name.lower():
        raise RuntimeError("Refusing to write application-wide reactivity fixtures outside a test database")

    command, project_id = sys.argv[1:3]
    with Session(engine, expire_on_commit=False) as session:
        uow = PostgresPersistenceUnitOfWork(session)
        email = f"{project_id}@example.test"
        if command == "create":
            uow.projects.save(Project(project_id=project_id, display_name="Application reactivity E2E", repository="test/reactivity"))
            uow.authorized_operators.save(AuthorizedOperator(email=email, display_name="Reactivity E2E"))
            token, _ = SessionManager(uow).create_session(email)
            print(json.dumps({"token": token, "operator_id": email}))
            return

        if command == "provider":
            uow.provider_model_registry.upsert_custom(CustomModelRequest(
                provider_id=f"e2e-{project_id}", harness_id=f"e2e-{project_id}",
                canonical_model_id="realtime-model", capabilities={"chat": True},
            ))
        elif command == "mcp":
            row = session.get(MCPConnectionModel, f"{project_id}-mcp")
            if row is None:
                row = MCPConnectionModel(
                    id=f"{project_id}-mcp", project_id=project_id,
                    name="Realtime MCP", endpoint=f"https://{project_id}.example.test/mcp",
                    transport="http", auth_type="bearer", status="PENDING",
                )
                session.add(row)
                session.flush()
            service = MCPConnectionService(session)
            service.discover = lambda _row: SimpleNamespace(tools=[], resources=[])
            service.refresh(project_id, row.id)
        elif command == "notice":
            PostgresOperationalNoticeRepository(session).create_idempotent(
                dedupe_key=f"{project_id}:notice", notice_type="run_completed", project_id=project_id,
                title="Reactividad E2E", message="La proyección llegó en tiempo real.", status="completed",
            )
        elif command == "preferences":
            PostgresOperatorNotificationPreferenceRepository(session).upsert(
                email, external_delivery_enabled=False, human_required=True,
                terminal_outcomes=False, stage_transitions=True,
            )
        else:
            raise ValueError(f"Unsupported fixture command: {command}")
        uow.commit()

    engine.dispose()


if __name__ == "__main__":
    main()
