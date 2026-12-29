from __future__ import annotations

from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from tests.conftest import InMemoryPersistenceUnitOfWork, setup_managed_repository_fixture

from minime.domain.enums import ExternalOutcome, OrchestrationStage
from minime.domain.models import ExternalActionResult, OrchestrationRun, Project
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.worktree_manager import WorktreeInfo, WorktreeManager


def _archived_change(doc_path: Path, change_name: str = "issue-263-doc-closing-idempotency") -> Path:
    archived = (
        doc_path
        / "openspec"
        / "changes"
        / "archive"
        / f"2026-11-04-{change_name}"
    )
    (archived / "specs" / "two-phase-pr-and-closure").mkdir(parents=True)
    for name in ("proposal.md", "design.md", "tasks.md"):
        (archived / name).write_text("archived artifact\n", encoding="utf-8")
    (archived / "specs" / "two-phase-pr-and-closure" / "spec.md").write_text(
        "## MODIFIED Requirements\n", encoding="utf-8"
    )
    (doc_path / "openspec" / "specs" / "two-phase-pr-and-closure").mkdir(parents=True)
    (doc_path / "openspec" / "specs" / "two-phase-pr-and-closure" / "spec.md").write_text(
        "## Requirements\n", encoding="utf-8"
    )
    return archived


def _init_git_repo(path: Path) -> str:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test User"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "test@example.invalid"], check=True
    )
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "commit", "--allow-empty", "-m", "test base"],
        check=True,
        capture_output=True,
        text=True,
    )
    return subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.mark.asyncio
async def test_completed_doc_close_cleanup_is_force_safe_and_idempotent(tmp_path: Path):
    from minime.domain.enums import OrchestrationStopOutcome

    repo = tmp_path / "doc-close-cleanup-repo"
    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow, "doc-close-project", repo, repo / ".minime" / "worktrees",
        canonical_repository_identity="github.com/example/doc-close-project",
    )
    run = OrchestrationRun(
        run_id="doc-close-run", project_id="doc-close-project",
        change_name="req-631-doc-close", base_sha="main",
        current_stage=OrchestrationStage.DOC_CLOSING,
    )
    uow.orchestration_runs.save(run)
    manager = WorktreeManager(repo, uow=uow)
    info = await manager.create_documentation_worktree(
        project_id=run.project_id, issue_number=631, issue_title="Doc Close",
        change_name=run.change_name, run_id=run.run_id,
    )
    (info.path / "doc-close.cache").write_text("dirty", encoding="utf-8")
    run.current_stage = OrchestrationStage.COMPLETED
    run.stop_outcome = OrchestrationStopOutcome.COMPLETED
    run.is_active = False
    uow.orchestration_runs.save(run)

    result = await manager.remove_clean_worktree_path(info.path, run.run_id, run.project_id)
    assert result.outcome == ExternalOutcome.SUCCESS
    assert not info.path.exists()
    repeated = await manager.remove_clean_worktree_path(info.path, run.run_id, run.project_id)
    assert repeated.reason_code.value == "ALREADY_ABSENT"


def test_doc_closing_probe_keeps_active_change_on_native_workflow_path(tmp_path: Path):
    change_name = "issue-263-doc-closing-idempotency"
    (tmp_path / "openspec" / "changes" / change_name).mkdir(parents=True)

    state, detail = NativeOrchestrationCoordinator._observe_doc_closing_change(
        tmp_path, change_name
    )

    assert state == "active"
    assert "active Change" in detail


def test_doc_closing_probe_recognizes_complete_date_prefixed_archive(tmp_path: Path):
    change_name = "issue-263-doc-closing-idempotency"
    _archived_change(tmp_path, change_name)

    state, detail = NativeOrchestrationCoordinator._observe_doc_closing_change(
        tmp_path, change_name
    )

    assert state == "archived_complete"
    assert "corresponding main specs" in detail


@pytest.mark.asyncio
async def test_doc_closing_dispatches_native_workflows_only_for_active_change(
    tmp_path: Path,
):
    change_name = "issue-263-doc-closing-idempotency"
    active = tmp_path / "active"
    (active / "openspec" / "changes" / change_name).mkdir(parents=True)
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: None,
        github_adapter=SimpleNamespace(),
        worktree_manager=SimpleNamespace(),
        agent_runner=SimpleNamespace(),
    )
    _init_git_repo(active)

    async def complete_archive(path, *_args, **_kwargs):
        (path / "openspec" / "changes" / change_name).rmdir()
        _archived_change(path, change_name)
        return True

    coordinator._run_sync_and_archive = AsyncMock(side_effect=complete_archive)

    active_result = await coordinator._ensure_doc_closing_sync_archive(
        active, "codex", change_name
    )

    assert active_result == (True, None)
    coordinator._run_sync_and_archive.assert_awaited_once_with(
        active, "codex", change_name, project_id=None, uow=None, run=None,
        operator_response=None, operator_action_id=None,
    )

    archived = tmp_path / "archived"
    _archived_change(archived, change_name)
    archived_head = _init_git_repo(archived)
    coordinator._run_sync_and_archive.reset_mock()
    archived_result = await coordinator._ensure_doc_closing_sync_archive(
        archived, "codex", change_name
    )

    assert archived_result == (True, None)
    coordinator._run_sync_and_archive.assert_not_awaited()
    assert subprocess.run(
        ["git", "-C", str(archived), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip() == archived_head


@pytest.mark.asyncio
async def test_reentry_commits_pending_openspec_paths_before_pr2(tmp_path: Path):
    doc_path = tmp_path / "doc"
    _init_git_repo(doc_path)
    _archived_change(doc_path)

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: None,
        github_adapter=SimpleNamespace(),
        worktree_manager=SimpleNamespace(),
        agent_runner=SimpleNamespace(),
    )

    result = await coordinator._ensure_doc_closing_sync_archive(
        doc_path, "codex", "issue-263-doc-closing-idempotency"
    )

    assert result == (True, None)
    assert subprocess.run(
        ["git", "-C", str(doc_path), "log", "-1", "--format=%s"],
        check=True, capture_output=True, text=True,
    ).stdout.strip() == "docs(issue-263-doc-closing-idempotency): sync specs and archive change"
    assert not subprocess.run(
        ["git", "-C", str(doc_path), "status", "--porcelain", "--", "openspec/"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.mark.asyncio
async def test_reentry_refuses_openspec_commit_with_unrelated_staged_paths(tmp_path: Path):
    doc_path = tmp_path / "doc"
    base_head = _init_git_repo(doc_path)
    _archived_change(doc_path)
    unrelated = doc_path / "notes.txt"
    unrelated.write_text("must not be included", encoding="utf-8")
    subprocess.run(["git", "-C", str(doc_path), "add", "notes.txt"], check=True)

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: None,
        github_adapter=SimpleNamespace(),
        worktree_manager=SimpleNamespace(),
        agent_runner=SimpleNamespace(),
    )

    result = await coordinator._ensure_doc_closing_sync_archive(
        doc_path, "codex", "issue-263-doc-closing-idempotency"
    )

    assert result[0] is False
    assert "unrelated paths are already staged" in result[1]
    assert subprocess.run(
        ["git", "-C", str(doc_path), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip() == base_head
    assert "notes.txt" in subprocess.run(
        ["git", "-C", str(doc_path), "diff", "--cached", "--name-only"],
        check=True, capture_output=True, text=True,
    ).stdout


@pytest.mark.parametrize("missing", ["proposal.md", "design.md", "tasks.md", "main_spec"])
def test_doc_closing_probe_does_not_accept_incomplete_archive(tmp_path: Path, missing: str):
    change_name = "issue-263-doc-closing-idempotency"
    archived = _archived_change(tmp_path, change_name)
    if missing == "main_spec":
        (tmp_path / "openspec" / "specs" / "two-phase-pr-and-closure" / "spec.md").unlink()
    else:
        (archived / missing).unlink()

    state, detail = NativeOrchestrationCoordinator._observe_doc_closing_change(
        tmp_path, change_name
    )

    assert state == "incomplete"
    assert detail


def test_doc_closing_probe_rejects_duplicate_archive_matches(tmp_path: Path):
    change_name = "issue-263-doc-closing-idempotency"
    _archived_change(tmp_path, change_name)
    duplicate = tmp_path / "openspec" / "changes" / "archive" / f"2026-11-03-{change_name}"
    duplicate.mkdir()

    state, detail = NativeOrchestrationCoordinator._observe_doc_closing_change(
        tmp_path, change_name
    )

    assert state == "ambiguous"
    assert "found 2" in detail


def test_doc_closing_probe_rejects_active_and_archived_change_together(tmp_path: Path):
    change_name = "issue-263-doc-closing-idempotency"
    _archived_change(tmp_path, change_name)
    (tmp_path / "openspec" / "changes" / change_name).mkdir(parents=True)

    state, detail = NativeOrchestrationCoordinator._observe_doc_closing_change(
        tmp_path, change_name
    )

    assert state == "ambiguous"
    assert "both an active Change" in detail


def test_doc_closing_probe_accepts_identical_native_archive_copy(tmp_path: Path):
    change_name = "issue-263-doc-closing-idempotency"
    archived = _archived_change(tmp_path, change_name)
    active = tmp_path / "openspec" / "changes" / change_name
    import shutil
    shutil.copytree(archived, active)

    state, detail = NativeOrchestrationCoordinator._observe_doc_closing_change(
        tmp_path, change_name
    )

    assert state == "archived_complete"
    assert "archive" in detail


@pytest.mark.asyncio
async def test_reentry_with_archived_change_skips_workflows_and_continues_to_pr2(
    tmp_path: Path,
):
    repo = tmp_path / "repo"
    worktree_parent = tmp_path / "worktrees"
    doc_worktree = worktree_parent / "doc-close-263-doc-closing-idempotency"
    candidate_worktree = worktree_parent / "request-263-doc-closing-idempotency"
    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow,
        "issue-263-project",
        repo,
        worktree_parent,
        canonical_repository_identity="github.com/silverberdi/mini-me-fixture",
    )
    uow.projects.save(
        Project(
            project_id="issue-263-project",
            display_name="DOC_CLOSING idempotency fixture",
            repository="silverberdi/mini-me-fixture",
        )
    )
    change_name = "issue-263-doc-closing-idempotency"
    _archived_change(doc_worktree, change_name)
    _init_git_repo(doc_worktree)

    run = OrchestrationRun(
        project_id="issue-263-project",
        run_id="run-doc-closing-263",
        change_name=change_name,
        base_sha="base-sha",
        current_stage=OrchestrationStage.DOC_CLOSING,
        resumable_stage=OrchestrationStage.DOC_CLOSING,
        stop_details={
            "issue_number": 263,
            "issue_title": "DOC_CLOSING idempotency fixture",
            "request_normalization": {"normalized_body": "Accepted fixture request"},
        },
    )
    uow.orchestration_runs.save(run)

    github = SimpleNamespace(
        _repo=object(),
        create_pull_request=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github-fixture",
                data={"number": 902, "html_url": "https://github.com/silverberdi/mini-me-fixture/pull/902"},
            )
        ),
        get_pull_request_details=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github-fixture",
                data={
                    "state": "open",
                    "head_sha": "dddddddddddddddddddddddddddddddddddddddd",
                    "head_branch": "doc-close-263-doc-closing-idempotency",
                    "base_branch": "main",
                },
            )
        ),
        merge_pull_request=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.FAILURE,
                source_adapter="github-fixture",
                data=None,
            )
        ),
    )
    worktrees = SimpleNamespace(
        create_request_worktree=AsyncMock(
            return_value=WorktreeInfo(
                path=candidate_worktree,
                branch_name="request-263-doc-closing-idempotency",
                base_sha="base-sha",
            )
        ),
        create_documentation_worktree=AsyncMock(
            return_value=WorktreeInfo(
                path=doc_worktree,
                branch_name="doc-close-263-doc-closing-idempotency",
                base_sha="merged-main-sha",
            )
        ),
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=github,
        worktree_manager=worktrees,
        agent_runner=SimpleNamespace(
            resolve_workflow=MagicMock(return_value=SimpleNamespace())
        ),
    )
    coordinator._push_branch = AsyncMock()
    coordinator._get_git_head_sha = AsyncMock(return_value="dddddddddddddddddddddddddddddddddddddddd")
    coordinator._run_sync_and_archive = AsyncMock(return_value=False)

    result = await coordinator.execute_project_request(
        "issue-263-project",
        target_run_id=run.run_id,
        thinker_provider="codex",
    )

    assert result.status == "PAUSED"
    assert result.current_stage == OrchestrationStage.PR2_PENDING
    assert "PR2" in result.message or "documentation PR2" in result.message
    coordinator._run_sync_and_archive.assert_not_awaited()
    github.create_pull_request.assert_awaited_once()
    assert github.create_pull_request.await_args.kwargs["branch"] == (
        "doc-close-263-doc-closing-idempotency"
    )
    assert github.create_pull_request.await_args.kwargs["head_sha"] == "dddddddddddddddddddddddddddddddddddddddd"


@pytest.mark.asyncio
async def test_reentry_when_pr2_already_merged_completes_cleanly(tmp_path: Path):
    repo = tmp_path / "repo"
    worktree_parent = tmp_path / "worktrees"
    doc_worktree = worktree_parent / "doc-close-264-already-merged"
    candidate_worktree = worktree_parent / "request-264-already-merged"
    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow,
        "issue-264-project",
        repo,
        worktree_parent,
        canonical_repository_identity="github.com/silverberdi/mini-me-fixture",
    )
    uow.projects.save(
        Project(
            project_id="issue-264-project",
            display_name="DOC_CLOSING already merged fixture",
            repository="silverberdi/mini-me-fixture",
        )
    )
    change_name = "issue-264-already-merged"
    _archived_change(doc_worktree, change_name)
    _init_git_repo(doc_worktree)

    run = OrchestrationRun(
        project_id="issue-264-project",
        run_id="run-doc-closing-264",
        change_name=change_name,
        base_sha="base-sha",
        current_stage=OrchestrationStage.PR2_PENDING,
        resumable_stage=OrchestrationStage.PR2_PENDING,
        stop_details={
            "issue_number": 264,
            "issue_title": "DOC_CLOSING already merged fixture",
            "request_normalization": {"normalized_body": "Accepted fixture request"},
            "pr1_number": 901,
            "pr1_url": "https://github.com/silverberdi/mini-me-fixture/pull/901",
            "pr2_number": 902,
            "pr2_url": "https://github.com/silverberdi/mini-me-fixture/pull/902",
            "pr2_head_sha": "a" * 40,
        },
    )
    uow.orchestration_runs.save(run)

    github = SimpleNamespace(
        _repo=object(),
        get_pull_request_details=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github-fixture",
                data={
                    "state": "closed",
                    "is_merged": True,
                    "merged": True,
                    "merged_at": "2026-11-22T17:00:00Z",
                    "merge_commit_sha": "b" * 40,
                    "head_sha": "a" * 40,
                    "head_branch": "doc-close-264-already-merged",
                    "base_branch": "main",
                },
            )
        ),
        merge_pull_request=AsyncMock(),
        close_issue=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github-fixture",
                data=True,
            )
        ),
        get_issue=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github-fixture",
                data={"number": 264, "state": "closed"},
            )
        ),
    )
    worktrees = SimpleNamespace(
        create_request_worktree=AsyncMock(
            return_value=WorktreeInfo(
                path=candidate_worktree,
                branch_name="request-264-already-merged",
                base_sha="base-sha",
            )
        ),
        create_documentation_worktree=AsyncMock(
            return_value=WorktreeInfo(
                path=doc_worktree,
                branch_name="doc-close-264-already-merged",
                base_sha="merged-main-sha",
            )
        ),
        remove_clean_worktree_path=AsyncMock(
            return_value=SimpleNamespace(outcome=ExternalOutcome.SUCCESS)
        ),
        format_documentation_branch_name=MagicMock(return_value="doc-close-264-already-merged"),
        resolve_worktree_parent_dir=MagicMock(return_value=worktree_parent),
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=github,
        worktree_manager=worktrees,
        agent_runner=SimpleNamespace(
            resolve_workflow=MagicMock(return_value=SimpleNamespace())
        ),
    )

    result = await coordinator.execute_project_request(
        "issue-264-project",
        target_run_id=run.run_id,
        thinker_provider="codex",
    )

    assert result.status == "COMPLETED"
    assert result.current_stage == OrchestrationStage.COMPLETED
    saved_run = uow.orchestration_runs.get_by_id(run.run_id)
    assert saved_run.is_active is False
    github.merge_pull_request.assert_not_awaited()
    github.close_issue.assert_awaited_once()


@pytest.mark.asyncio
async def test_reentry_when_pr2_creation_reuses_already_merged_pr(tmp_path: Path):
    repo = tmp_path / "repo"
    worktree_parent = tmp_path / "worktrees"
    doc_worktree = worktree_parent / "doc-close-265-create-merged"
    candidate_worktree = worktree_parent / "request-265-create-merged"
    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow,
        "issue-265-project",
        repo,
        worktree_parent,
        canonical_repository_identity="github.com/silverberdi/mini-me-fixture",
    )
    uow.projects.save(
        Project(
            project_id="issue-265-project",
            display_name="DOC_CLOSING reuse merged fixture",
            repository="silverberdi/mini-me-fixture",
        )
    )
    change_name = "issue-265-create-merged"
    _archived_change(doc_worktree, change_name)
    _init_git_repo(doc_worktree)

    run = OrchestrationRun(
        project_id="issue-265-project",
        run_id="run-doc-closing-265",
        change_name=change_name,
        base_sha="base-sha",
        current_stage=OrchestrationStage.DOC_CLOSING,
        resumable_stage=OrchestrationStage.DOC_CLOSING,
        stop_details={
            "issue_number": 265,
            "issue_title": "DOC_CLOSING reuse merged fixture",
            "request_normalization": {"normalized_body": "Accepted fixture request"},
            "pr1_number": 903,
            "pr1_url": "https://github.com/silverberdi/mini-me-fixture/pull/903",
        },
    )
    uow.orchestration_runs.save(run)

    github = SimpleNamespace(
        _repo=object(),
        create_pull_request=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github_rest",
                data={
                    "number": 904,
                    "html_url": "https://github.com/silverberdi/mini-me-fixture/pull/904",
                    "state": "closed",
                    "merged": True,
                    "head_sha": "a" * 40,
                },
            )
        ),
        get_pull_request_details=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github-fixture",
                data={
                    "state": "closed",
                    "is_merged": True,
                    "merged": True,
                    "merged_at": "2026-11-22T17:00:00Z",
                    "merge_commit_sha": "b" * 40,
                    "head_sha": "a" * 40,
                    "head_branch": "doc-close-265-create-merged",
                    "base_branch": "main",
                },
            )
        ),
        merge_pull_request=AsyncMock(),
        close_issue=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github-fixture",
                data=True,
            )
        ),
        get_issue=AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github-fixture",
                data={"number": 265, "state": "closed"},
            )
        ),
    )
    worktrees = SimpleNamespace(
        create_request_worktree=AsyncMock(
            return_value=WorktreeInfo(
                path=candidate_worktree,
                branch_name="request-265-create-merged",
                base_sha="base-sha",
            )
        ),
        create_documentation_worktree=AsyncMock(
            return_value=WorktreeInfo(
                path=doc_worktree,
                branch_name="doc-close-265-create-merged",
                base_sha="merged-main-sha",
            )
        ),
        remove_clean_worktree_path=AsyncMock(
            return_value=SimpleNamespace(outcome=ExternalOutcome.SUCCESS)
        ),
        format_documentation_branch_name=MagicMock(return_value="doc-close-265-create-merged"),
        resolve_worktree_parent_dir=MagicMock(return_value=worktree_parent),
    )
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=github,
        worktree_manager=worktrees,
        agent_runner=SimpleNamespace(
            resolve_workflow=MagicMock(return_value=SimpleNamespace())
        ),
    )
    coordinator._push_branch = AsyncMock()
    coordinator._get_git_head_sha = AsyncMock(return_value="c" * 40)

    result = await coordinator.execute_project_request(
        "issue-265-project",
        target_run_id=run.run_id,
        thinker_provider="codex",
    )

    assert result.status == "COMPLETED"
    assert result.current_stage == OrchestrationStage.COMPLETED
    saved_run = uow.orchestration_runs.get_by_id(run.run_id)
    assert saved_run.is_active is False
    assert saved_run.stop_details.get("pr2_number") == 904
    github.merge_pull_request.assert_not_awaited()
    github.close_issue.assert_awaited_once()


def test_github_adapter_create_pr_reuses_existing_when_merged():
    from minime.adapters.github import GitHubAdapter
    from unittest.mock import patch

    adapter = GitHubAdapter(token="fake-token")
    with patch.object(
        adapter,
        "get_pull_request",
        return_value=ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="github_rest",
            data={
                "number": 42,
                "head_sha": "old-sha-12345",
                "state": "closed",
                "merged": True,
            },
        ),
    ):
        result = adapter.create_pull_request(
            repository="silverberdi/test-repo",
            branch="doc-close-42",
            base="main",
            title="Docs",
            body="Docs body",
            head_sha="new-sha-67890",
            draft=False,
        )
        assert result.outcome == ExternalOutcome.SUCCESS
        assert result.reason_code.value == "REUSED_EXISTING"
        assert result.data["number"] == 42


def test_doc_closing_main_specs_already_synced_accepts_pre_synced_specs(tmp_path: Path):
    change_name = "req-51-pre-synced"
    delta_spec = tmp_path / "openspec" / "changes" / change_name / "specs" / "cap" / "spec.md"
    main_spec = tmp_path / "openspec" / "specs" / "cap" / "spec.md"
    delta_spec.parent.mkdir(parents=True, exist_ok=True)
    main_spec.parent.mkdir(parents=True, exist_ok=True)
    delta_spec.write_text(
        "# Spec Delta\n\n## ADDED Requirements\n\n### Requirement: Persist checkpoint\n\n"
        "## REMOVED Requirements\n\n### Requirement: Legacy endpoint\n",
        encoding="utf-8",
    )
    main_spec.write_text(
        "# Cap Specification\n\n## Requirements\n\n### Requirement: Persist checkpoint\n",
        encoding="utf-8",
    )
    expected = {Path("openspec/specs/cap/spec.md")}

    assert NativeOrchestrationCoordinator._doc_closing_main_specs_already_synced(
        tmp_path, change_name, expected
    ) is True


def test_doc_closing_main_specs_already_synced_rejects_unsynced_specs(tmp_path: Path):
    change_name = "req-51-unsynced"
    delta_spec = tmp_path / "openspec" / "changes" / change_name / "specs" / "cap" / "spec.md"
    main_spec = tmp_path / "openspec" / "specs" / "cap" / "spec.md"
    delta_spec.parent.mkdir(parents=True, exist_ok=True)
    main_spec.parent.mkdir(parents=True, exist_ok=True)
    delta_spec.write_text(
        "# Spec Delta\n\n## ADDED Requirements\n\n### Requirement: Missing requirement\n",
        encoding="utf-8",
    )
    main_spec.write_text("# Cap Specification\n\n## Requirements\n", encoding="utf-8")
    expected = {Path("openspec/specs/cap/spec.md")}

    assert NativeOrchestrationCoordinator._doc_closing_main_specs_already_synced(
        tmp_path, change_name, expected
    ) is False

