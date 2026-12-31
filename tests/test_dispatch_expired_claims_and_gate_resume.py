"""Tests for expired dispatch claim handling and single-step structural gate resume."""

from __future__ import annotations

import inspect
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from minime.db.models import (
    OrchestrationRunModel,
    ProjectModel,
    RecoveryClaimModel,
)
from minime.db.session import DatabaseSessionManager
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


def test_dispatch_ignores_expired_project_claim_and_admits_new_owner() -> None:
    db_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not db_url:
        pytest.skip("MINIME_TEST_DATABASE_URL is required for PostgreSQL advisory lock tests")

    mgr = DatabaseSessionManager(db_url)
    project_id = f"proj-{uuid4().hex[:8]}"
    run_id = f"run-{uuid4().hex[:8]}"
    claim_key = f"dispatch:project:{project_id}"
    now = datetime.now(UTC)

    with mgr.session() as session:
        session.add(
            ProjectModel(
                id=project_id,
                display_name="Test Project",
                repository="silverberdi/mini-me",
                base_branch="main",
                status="ACTIVE",
            )
        )
        session.add(
            OrchestrationRunModel(
                id=run_id,
                project_id=project_id,
                change_name="req-test",
                base_sha="abc123",
                current_stage="PROPOSAL_REVIEW",
                resumable_stage="PROPOSAL_REVIEW",
                current_generation=1,
                is_active=True,
            )
        )
        session.add(
            RecoveryClaimModel(
                claim_key=claim_key,
                fence_token=1,
                owner_instance_id="cli-scheduler:dead",
                claimed_at=now - timedelta(minutes=7),
                heartbeat_at=now - timedelta(minutes=7),
                lease_expires_at=now - timedelta(minutes=5),
                released_at=None,
            )
        )
        session.commit()

        svc = DurableSequentialDispatcher(session)
        decision = svc.take(
            project_id=project_id,
            run_id=run_id,
            stage="PROPOSAL_REVIEW",
            generation=1,
            candidate_sha=None,
            owner_instance_id="api-worker:new",
        )
        assert decision.status == "DISPATCH"
        refreshed = session.get(RecoveryClaimModel, claim_key)
        assert refreshed is not None
        assert refreshed.owner_instance_id == "api-worker:new"
        assert refreshed.released_at is None
        assert refreshed.lease_expires_at > now
        session.rollback()


def test_structural_gate_retry_condition_clears_needs_auth_requirement() -> None:
    src = inspect.getsource(NativeOrchestrationCoordinator)
    assert "structural_gate_retry_authorized" in src
    assert 'active_gate.get("gate") == "structural_improvement_required"' in src
    assert "and not structural_gate_retry_authorized" in src


def test_has_explicit_result_accepts_verdict_first_review_with_trailing_notes() -> None:
    from minime.services.opencode_adapter import _has_explicit_result

    stdout = (
        "```json",
        '{"verdict":"READY_TO_MERGE","summary":"Propuesta coherente y segura.","findings":[]}',
        "```",
        "",
        "Notas adicionales de revisión.",
    )
    assert _has_explicit_result(stdout, operation="review")
    assert _has_explicit_result(
        ('{"verdict":"CHANGES_REQUIRED","summary":"Falta caso.","findings":[{"severity":"MAJOR"}]}', "Nota al final."),
        operation="review",
    )
