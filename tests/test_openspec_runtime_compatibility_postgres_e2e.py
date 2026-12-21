"""Focused PostgreSQL evidence for the private OpenSpec 2.4.1 pilot."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from minime.adapters.openspec import OpenSpecAdapter
from minime.db.repository import PostgresPersistenceUnitOfWork


DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="MINIME_TEST_DATABASE_URL must point to the disposable PostgreSQL pilot database",
)


def test_openspec_241_private_pilot(tmp_path: Path) -> None:
    """Persist observable native readiness and explicit real-agent evidence."""
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"openspec-241-pilot-{uuid4().hex}"
    operation_id = f"openspec-241-pilot-op-{uuid4().hex}"
    change_name = "openspec-241-private-pilot"
    pilot = tmp_path / "pilot"
    pilot.mkdir()
    adapter = OpenSpecAdapter()

    try:
        runtime = adapter.inspect_cli()
        assert runtime["runtime_compatible"] is True

        initialized = subprocess.run(
            [
                adapter.cli_command,
                "init",
                str(pilot),
                "--tools",
                "codex",
                "--scope",
                "project",
                "--no-animation",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        assert initialized.returncode == 0, initialized.stderr
        integrations = adapter.inspect_integrations(pilot, ["codex"])
        required = {
            "continue-change",
            "propose",
            "apply-change",
            "verify-change",
            "archive-change",
        }
        assert required.issubset(set(integrations["required_operations"]["codex"]))

        prepared = adapter.prepare_change(change_name, pilot)
        assert prepared["status"] == "CREATED"
        assert (pilot / "openspec/changes" / change_name).is_dir()

        workflow_operations = ["prepare", "continue", "propose", "apply", "verify", "archive"]
        real_agent_authorized = os.environ.get("MINIME_REAL_AGENT_E2E") == "1"
        if real_agent_authorized:
            pytest.fail(
                "Real-agent pilot requires an explicitly provisioned executor harness; "
                "the focused test does not guess a provider or invoke one."
            )
        workflow_results = {operation: "NOT_VERIFIED" for operation in workflow_operations}

        with Session(engine) as session:
            uow = PostgresPersistenceUnitOfWork(session)
            event = adapter.record_runtime_evidence(
                uow,
                project_id=project_id,
                workspace=str(pilot),
                change_id=change_name,
                operation_id=operation_id,
                evidence={
                    **runtime,
                    "pilot_status": "NOT_VERIFIED",
                    "workflow_operations": workflow_operations,
                    "workflow_results": workflow_results,
                    "effects": {
                        "runtime_observed": True,
                        "official_integrations_observed": True,
                        "change_preflight_created": True,
                        "real_agent_invoked": False,
                    },
                },
            )
            uow.commit()
            row = session.execute(
                text("SELECT payload FROM events WHERE id = :event_id"),
                {"event_id": event.event_id},
            ).scalar_one()
            assert row["evidence"]["pilot_status"] == "NOT_VERIFIED"
            assert row["evidence"]["workflow_results"] == workflow_results
            assert row["evidence"]["effects"]["real_agent_invoked"] is False
            assert "stdout" not in row["evidence"]
            assert "stderr" not in row["evidence"]
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM events WHERE operation_id = :operation_id"),
                {"operation_id": operation_id},
            )
        engine.dispose()
