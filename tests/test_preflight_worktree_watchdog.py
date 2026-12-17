"""Focused tests for #706: post-PR1 worktree consistency, preflight error visibility, and WD process-absence semantics."""

from __future__ import annotations

import asyncio
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from minime.cli.main import _clear_scheduler_preflight_error, _record_scheduler_preflight_error
from minime.domain.enums import (
    ExternalOutcome,
    ExternalReasonCode,
    OrchestrationStage,
    WorkspaceRole,
    WorktreeCreationState,
)
from minime.domain.models import ExternalActionResult
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.watchdog_service import WatchdogObservationService
from minime.services.worktree_manager import WorktreeManager


def _git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(cwd), *args], text=True).strip()


def test_post_pr1_failure_clears_current_candidate_sha_and_removes_ownership_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "app.txt").write_text("v1\n")
    _git(repo, "add", "app.txt")
    _git(repo, "commit", "-m", "initial")
    base_sha = _git(repo, "rev-parse", "HEAD")

    wt_path = repo / ".minime" / "worktrees" / "wt-152"
    wt_path.parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", "-b", "request-152-test", str(wt_path), base_sha)
    assert wt_path.exists()

    # Advance main (representing merged PR1)
    (repo / "app.txt").write_text("v2\n")
    _git(repo, "commit", "-am", "merge pr1")
    merged_sha = _git(repo, "rev-parse", "HEAD")

    run = SimpleNamespace(
        run_id="run-152",
        project_id="multiplo",
        change_name="req-152",
        active_job_id=None,
        base_sha=base_sha,
        candidate_sha="deadbeef",
        current_candidate_sha="deadbeef",
        current_stage=OrchestrationStage.POST_PR1_E2E_PENDING,
        human_gate=None,
        stop_outcome=None,
        is_active=False,
        stop_details={
            "pr1_number": 10,
            "pr1_merge_commit_sha": merged_sha,
            "post_pr1_e2e_correction_attempts": 0,
        },
    )
    ownership = SimpleNamespace(
        worktree_id="wt-152",
        project_id="multiplo",
        job_id="run-152",
        run_id="run-152",
        canonical_worktree_path=str(wt_path.resolve()),
        branch="request-152-test",
        source_base_sha=base_sha,
        creation_state=WorktreeCreationState.CREATED,
    )
    binding = SimpleNamespace(
        is_valid=True,
        mismatch_reasons=[],
        managed_repository_root=str(repo.resolve()),
        worktree_parent_dir=str((repo / ".minime" / "worktrees").resolve()),
        canonical_repository_identity="example/repo",
        remote_name="origin",
    )
    uow = SimpleNamespace(
        projects=SimpleNamespace(
            get_by_id=lambda _pid: SimpleNamespace(
                deployment_preview={
                    "enabled": True,
                    "environment_name": "staging",
                    "e2e_check_name": "e2e-staging",
                },
                execution_policy={"max_correction_attempts": 2},
            )
        ),
        project_managed_repository_bindings=SimpleNamespace(get_by_project_id=lambda _pid: binding),
        orchestration_runs=SimpleNamespace(save=MagicMock(), get_by_id=lambda _id: run),
        orchestration_stage_events=SimpleNamespace(save=MagicMock(), list_by_run=lambda _id: []),
        orchestration_worktree_ownerships=SimpleNamespace(
            list_by_run=lambda _id: [ownership],
            get_by_canonical_path=lambda _p: ownership,
            delete=MagicMock(),
            save=MagicMock(),
        ),
        git_operations=SimpleNamespace(save=MagicMock(), update_status=MagicMock()),
        jobs=None,
        worktree_ownership=None,
        commit=MagicMock(),
    )

    github_adapter = SimpleNamespace(
        get_check_run_status=MagicMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github",
                reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
                data={
                    "head_sha": merged_sha,
                    "check_name": "e2e-staging",
                    "status": "completed",
                    "conclusion": "failure",
                    "html_url": "https://github.com/example/runs/1",
                    "check_run_id": 123,
                },
            )
        )
    )
    workspace_guard = SimpleNamespace(
        evaluate_mutation=lambda _req: SimpleNamespace(
            allowed=True,
            workspace_role=WorkspaceRole.MANAGED_REPOSITORY,
            outcome=ExternalOutcome.SUCCESS,
            provider_detail="",
        )
    )
    real_worktree_manager = WorktreeManager(repo, uow=uow, workspace_guard=workspace_guard)
    coord = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=github_adapter,
        ticket_adapter=MagicMock(),
        worktree_manager=real_worktree_manager,
        agent_runner=MagicMock(),
    )
    res = asyncio.run(
        coord._evaluate_post_pr1_e2e_gate(
            uow=uow,
            run=run,
            repository="example/repo",
            worktree_info=None,
        )
    )
    assert res is not None
    assert res.current_stage == OrchestrationStage.IMPLEMENTING
    assert run.candidate_sha is None
    assert run.current_candidate_sha is None
    assert run.base_sha == merged_sha
    assert not wt_path.exists()


def test_scheduler_preflight_error_is_persisted_deduped_and_visible_to_watchdog() -> None:
    run = SimpleNamespace(
        run_id="run-706",
        project_id="multiplo",
        change_name="req-152",
        current_stage=OrchestrationStage.IMPLEMENTING,
        current_candidate_sha=None,
        current_generation=1,
        is_active=True,
        stop_details={},
        updated_at=datetime.now(UTC) - timedelta(minutes=6),
    )
    saved_count = 0

    class _Uow:
        def __init__(self) -> None:
            self.orchestration_runs = SimpleNamespace(
                get_active_for_project=lambda _pid: run,
                save=self._save,
            )

        def _save(self, _r: object) -> None:
            nonlocal saved_count
            saved_count += 1

        def commit(self) -> None:
            pass

        def __enter__(self) -> "_Uow":
            return self

        def __exit__(self, *args: object) -> None:
            pass

    exc = RuntimeError("Existing request worktree HEAD does not match its source base or durable candidate.")
    _record_scheduler_preflight_error(_Uow, "multiplo", exc)
    _record_scheduler_preflight_error(_Uow, "multiplo", exc)  # identical tick -> deduped
    assert saved_count == 1
    assert "last_preflight_error" in run.stop_details
    assert "worktree HEAD does not match" in run.stop_details["last_preflight_error"]["message"]

    wd = WatchdogObservationService()
    obs = wd.observe(
        run=run,
        events=[],
        job_logs=[],
        threshold_minutes=3,
        now=datetime.now(UTC),
    )
    assert obs is not None
    assert obs["root_cause"] == "no_recent_activity"
    assert obs["evidence"]["attempt_id"] is None
    assert obs["evidence"]["child_process_state"] == "NONE"
    assert obs["evidence"]["process_absence_proven"] is True
    assert "last_preflight_error" in obs["evidence"]["run_context"]

    _clear_scheduler_preflight_error(_Uow, "multiplo")
    assert "last_preflight_error" not in run.stop_details
