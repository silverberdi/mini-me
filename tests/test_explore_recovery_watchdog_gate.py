"""Unit tests for clearing watchdog_escalation gate on explicit Explore recovery."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.domain.enums import (
    HumanGate,
    OperatorActionStatus,
    OperatorActionType,
    OrchestrationStage,
    OrchestrationStopOutcome,
)
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.watchdog_service import WatchdogObservationService


def test_watchdog_ignores_run_with_active_recovery_hold_when_not_forced() -> None:
    watchdog = WatchdogObservationService()
    run = SimpleNamespace(
        run_id="run-745",
        project_id="picas-fijas",
        change_name="req-26-test",
        current_stage=OrchestrationStage.EXPLORING,
        human_gate=None,
        stop_outcome=None,
        is_active=True,
        current_generation=1,
        current_candidate_sha=None,
        active_job_id=None,
        updated_at=datetime.now(UTC) - timedelta(minutes=20),
        stop_details={"recovery_hold": {"stage": "explore"}},
    )

    assert watchdog.observe(run, [], force=False) is None


@pytest.mark.parametrize("gate_name", ["watchdog_escalation", "structural_improvement_required", "any_other_gate"])
@pytest.mark.asyncio
async def test_explore_recovery_authorization_clears_watchdog_escalation_gate(
    tmp_path: Path,
    gate_name: str,
) -> None:
    run = SimpleNamespace(
        run_id="run-745",
        project_id="picas-fijas",
        change_name="req-26-test",
        current_stage=OrchestrationStage.EXPLORING,
        resumable_stage=OrchestrationStage.EXPLORING,
        human_gate=HumanGate.NEEDS_HUMAN,
        stop_outcome=OrchestrationStopOutcome.NEEDS_HUMAN,
        current_generation=1,
        current_candidate_sha=None,
        active_job_id="job-1",
        is_active=True,
        stop_details={
            "issue_number": 26,
            "request_normalization": {
                "issue_number": 26,
                "original_body": "Body",
                "normalized_body": "Body",
                "original_body_sha256": hashlib.sha256(b"Body").hexdigest(),
                "normalized_body_sha256": hashlib.sha256(b"Body").hexdigest(),
                "already_normalized": True,
            },
            "human_payload": {
                "gate": gate_name,
                "gate_id": "wd-1",
                "question": "Autorizar repetir Explore",
            },
            "recovery_hold": {"stage": "explore"},
            "explore_attempt": {"attempt_id": "att-1", "status": "FAILED"},
        },
    )
    explore_action = SimpleNamespace(
        action_request_id="req-auth-1",
        action_type=OperatorActionType.RETRY,
        status=OperatorActionStatus.ACCEPTED,
        parameters_json={"stage": "explore"},
    )
    uow = MagicMock()
    uow.projects.get.return_value = SimpleNamespace(
        project_id="picas-fijas",
        repository="Pilopia/picas-fijas",
        base_branch="main",
        status="ACTIVE",
        agent_profiles=None,
        execution_policy=None,
        provider_connections=None,
    )
    uow.orchestration_runs.get_by_id.return_value = run
    uow.orchestration_runs.get_for_update.return_value = run
    uow.orchestration_runs.get_active_by_project.return_value = run
    uow.orchestration_runs.get_active_for_project.return_value = run
    uow.orchestration_runs.get_active_run.return_value = run
    uow.operator_actions.get_by_request_id.return_value = explore_action
    uow.operator_actions.list_by_run.return_value = []
    uow.watchdog.get_by_run_stage_generation.return_value = {"id": "diag-1"}
    uow.__enter__.return_value = uow
    uow.__exit__.return_value = False

    github_adapter = MagicMock()
    github_adapter.get_issue_with_comments.return_value = (
        SimpleNamespace(number=26, title="Logo", body="Body", state="open"),
        [],
    )
    worktree_manager = MagicMock()
    worktree_manager.ensure_worktree.return_value = tmp_path
    worktree_manager.create_request_worktree = AsyncMock(
        return_value=SimpleNamespace(
            path=tmp_path,
            worktree_path=tmp_path,
            branch_name="feat/req-26",
            base_sha="abc123",
            head_sha="abc123",
        )
    )

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=github_adapter,
        worktree_manager=worktree_manager,
        agent_runner=MagicMock(),
    )
    coordinator._project_repo_root = MagicMock(return_value=tmp_path)
    coordinator._git_run = AsyncMock(return_value=SimpleNamespace(stdout=""))
    coordinator._prepare_native_dispatch = MagicMock(
        return_value=(
            "act-1",
            "att-2",
            SimpleNamespace(
                claim_key="run:run-745",
                owner_instance_id="explore:1",
                fence_token=1,
                lease_expires_at=None,
            ),
        )
    )
    coordinator._run_native_dispatch = AsyncMock(
        return_value={
            "status": "HUMAN_REQUIRED",
            "message": "ok",
            "human_payload": {"question": "confirm"},
        }
    )

    result = await coordinator.execute_project_request(
        "picas-fijas",
        operator_action_id="req-auth-1",
        explore_recovery_authorization_id="req-auth-1",
    )

    assert result.current_stage == OrchestrationStage.EXPLORING
    uow.watchdog.update_diagnosis.assert_called_once_with(
        "diag-1",
        {"status": "RESOLVED", "action": "explore_recovery_authorized"},
    )
    coordinator._run_native_dispatch.assert_awaited_once()
    assert coordinator._run_native_dispatch.await_args.kwargs["authorized_retry"] is True
