"""Tests for Git worktree lifecycle and implementer subprocess runner."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from tests.conftest import InMemoryPersistenceUnitOfWork, setup_managed_repository_fixture

from minime.adapters.github import GitHubAdapter
from minime.config import AppConfig, CliInvocationConfig, ProviderConfig, load_config
from minime.services.agent_confinement import AgentProcessConfinement
from minime.services.implementer_runner import CliImplementerRunner, runner_for_implementer
from minime.services.reviewer_runner import CliReviewerRunner, runner_for_reviewer
from minime.services.worktree_manager import WorktreeManager


async def run(cmd: list[str], cwd: Path) -> None:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    assert proc.returncode == 0, (stdout.decode(), stderr.decode())


async def setup_test_repo(
    repo_path: Path, uow: InMemoryPersistenceUnitOfWork, project_id: str = "test-project"
) -> None:
    setup_managed_repository_fixture(
        uow,
        project_id,
        repo_path,
        repo_path / ".minime" / "worktrees",
        canonical_repository_identity=f"github.com/org/{project_id}",
    )


@pytest.mark.asyncio
async def test_worktree_manager_create_collision_and_cleanup(tmp_path):
    repo = tmp_path / "repo"
    uow = InMemoryPersistenceUnitOfWork()
    await setup_test_repo(repo, uow, "job-1-proj")
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import Job, OrchestrationRun, utc_now

    uow.jobs.save(
        Job(
            job_id="job-1",
            project_id="job-1-proj",
            change_name="002-implementation-pipeline",
            implementer_role="codex",
        )
    )
    uow.orchestration_runs.save(
        OrchestrationRun(
            run_id="run-1",
            active_job_id="job-1",
            project_id="job-1-proj",
            change_name="002-implementation-pipeline",
            base_sha="main",
            current_stage=OrchestrationStage.IMPLEMENTING,
            resumable_stage=OrchestrationStage.IMPLEMENTING,
            is_active=True,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
    )

    manager = WorktreeManager(repo, uow=uow)
    info = await manager.create_worktree(
        "job-1", "002-implementation-pipeline", "main", project_id="job-1-proj", run_id="run-1"
    )

    assert info.path.exists()
    assert info.branch_name.startswith("minime/002-implementation-pipeline-job-1")
    assert await manager.current_sha(info.path) == info.base_sha

    from minime.services.lifecycle_gates import ApplyAttributionGate

    cache_paths = (
        ".angular/cache/compiler/entry.bin",
        ".turbo/cache.bin",
        ".next/cache/webpack/entry.bin",
        "node_modules/.cache/tool/entry.bin",
    )
    for relative in cache_paths:
        cache_file = info.path / relative
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_bytes(b"generated")
    ordinary = info.path / "unrelated.tmp"
    ordinary.write_text("keep visible", encoding="utf-8")
    exclude_path = Path(
        await manager._git(["rev-parse", "--git-path", "info/exclude"], cwd=info.path)
    )
    await manager._ensure_generated_cache_excludes(info.path)
    exclude_text = exclude_path.read_text(encoding="utf-8")
    assert all(pattern in exclude_text.splitlines() for pattern in manager.GENERATED_CACHE_EXCLUDES)
    for relative in cache_paths:
        assert await manager._git(
            ["check-ignore", "--quiet", "--no-index", "--", relative], cwd=info.path
        ) == ""
    assert "unrelated.tmp" in ApplyAttributionGate._implementation_paths(info.path, info.base_sha, "openspec")
    assert all(
        path not in ApplyAttributionGate._implementation_paths(info.path, info.base_sha, "openspec")
        for path in cache_paths
    )

    with pytest.raises(ValueError, match="not empty"):
        await manager.create_worktree(
            "job-1", "002-implementation-pipeline", "main", project_id="job-1-proj", run_id="run-1"
        )

    ordinary.unlink()
    await manager.cleanup_worktree("job-1", project_id="job-1-proj")
    assert not info.path.exists()


@pytest.mark.asyncio
async def test_terminal_cleanup_forces_dirty_worktree_and_prunes_git_metadata(tmp_path):
    from minime.domain.enums import OrchestrationStage, OrchestrationStopOutcome, WorktreeCreationState
    from minime.domain.models import OrchestrationRun

    repo = tmp_path / "terminal-cleanup-repo"
    uow = InMemoryPersistenceUnitOfWork()
    await setup_test_repo(repo, uow, "terminal-cleanup-project")
    run = OrchestrationRun(
        run_id="terminal-run",
        project_id="terminal-cleanup-project",
        change_name="req-631-terminal-cleanup",
        base_sha="main",
        current_stage=OrchestrationStage.IMPLEMENTING,
    )
    uow.orchestration_runs.save(run)
    manager = WorktreeManager(repo, uow=uow)
    info = await manager.create_worktree(
        "terminal-run", run.change_name, "main",
        project_id=run.project_id, run_id=run.run_id,
    )
    (info.path / "cache.tmp").write_text("dirty", encoding="utf-8")

    preserved = await manager.remove_clean_worktree_path(info.path, run.run_id, run.project_id)
    assert preserved.reason_code.value == "POLICY_DENIED"
    assert info.path.exists()

    run.stop_outcome = OrchestrationStopOutcome.COMPLETED
    run.current_stage = OrchestrationStage.COMPLETED
    run.is_active = False
    uow.orchestration_runs.save(run)
    cleaned = await manager.remove_clean_worktree_path(info.path, run.run_id, run.project_id)
    assert cleaned.outcome.value == "SUCCESS"
    assert not info.path.exists()
    assert str(info.path.resolve()) not in (
        await manager._git(["worktree", "list", "--porcelain"], cwd=repo)
    )
    owner = uow.orchestration_worktree_ownerships.get_by_canonical_path(str(info.path.resolve()))
    assert owner is not None
    assert owner.creation_state == WorktreeCreationState.DELETED
    assert owner.source_base_sha == info.base_sha

    repeated = await manager.remove_clean_worktree_path(info.path, run.run_id, run.project_id)
    assert repeated.reason_code.value == "ALREADY_ABSENT"


@pytest.mark.asyncio
async def test_request_admission_prunes_terminal_owner_and_rejects_active_owner(tmp_path):
    from minime.domain.enums import OrchestrationStage, OrchestrationStopOutcome
    from minime.domain.models import OrchestrationRun

    repo = tmp_path / "admission-repo"
    uow = InMemoryPersistenceUnitOfWork()
    await setup_test_repo(repo, uow, "admission-project")
    manager = WorktreeManager(repo, uow=uow)
    first = OrchestrationRun(
        run_id="old-run", project_id="admission-project", change_name="req-631-adoption",
        base_sha="main", current_stage=OrchestrationStage.IMPLEMENTING,
    )
    uow.orchestration_runs.save(first)
    old = await manager.create_request_worktree(
        project_id=first.project_id, issue_number=631, issue_title="Adoption",
        run_id=first.run_id, change_name=first.change_name,
    )
    (old.path / "untracked.cache").write_text("terminal orphan", encoding="utf-8")
    first.stop_outcome = OrchestrationStopOutcome.CANCELLED
    first.is_active = False
    uow.orchestration_runs.save(first)

    second = OrchestrationRun(
        run_id="new-run", project_id=first.project_id, change_name=first.change_name,
        base_sha="main", current_stage=OrchestrationStage.IMPLEMENTING,
    )
    uow.orchestration_runs.save(second)
    new = await manager.create_request_worktree(
        project_id=second.project_id, issue_number=631, issue_title="Adoption",
        run_id=second.run_id, change_name=second.change_name,
    )
    assert new.path.exists()
    assert uow.orchestration_worktree_ownerships.get_by_canonical_path(str(old.path.resolve())).run_id == second.run_id

    third = OrchestrationRun(
        run_id="active-run", project_id=first.project_id, change_name="req-631-active",
        base_sha="main", current_stage=OrchestrationStage.IMPLEMENTING,
    )
    uow.orchestration_runs.save(third)
    active = await manager.create_request_worktree(
        project_id=third.project_id, issue_number=631, issue_title="Active",
        run_id=third.run_id, change_name=third.change_name,
    )
    with pytest.raises(RuntimeError, match="active Run"):
        await manager.create_request_worktree(
            project_id=third.project_id, issue_number=631, issue_title="Active",
            run_id="replacement-run", change_name=third.change_name,
        )
    assert active.path.exists()


@pytest.mark.asyncio
async def test_new_worktree_links_only_ignored_root_and_frontend_dependencies(tmp_path):
    repo = tmp_path / "repo"
    frontend = repo / "frontend"
    frontend.mkdir(parents=True)
    (repo / ".gitignore").write_text("node_modules\n", encoding="utf-8")
    (repo / "package.json").write_text('{"name":"root"}\n', encoding="utf-8")
    (frontend / "package.json").write_text('{"name":"frontend"}\n', encoding="utf-8")
    (repo / "node_modules" / "root-package").mkdir(parents=True)
    (frontend / "node_modules" / "frontend-package").mkdir(parents=True)
    uow = InMemoryPersistenceUnitOfWork()
    await setup_test_repo(repo, uow, "deps-project")
    worktree = tmp_path / "candidate"
    await run(["git", "worktree", "add", "--detach", str(worktree), "HEAD"], repo)

    manager = WorktreeManager(repo, uow=uow)
    await manager._link_installed_node_dependencies(worktree)

    assert (worktree / "node_modules").is_symlink()
    assert (worktree / "frontend" / "node_modules").is_symlink()
    assert (worktree / "node_modules" / "root-package").is_dir()
    assert (worktree / "frontend" / "node_modules" / "frontend-package").is_dir()
    assert await manager._git(["status", "--porcelain", "--untracked-files=all", "--", "frontend/node_modules"], cwd=worktree) == ""
    assert await manager._git(["ls-files", "--", "node_modules", "frontend/node_modules"], cwd=worktree) == ""


@pytest.mark.asyncio
async def test_new_worktree_does_not_create_links_for_missing_installs(tmp_path):
    repo = tmp_path / "repo"
    (repo / "frontend").mkdir(parents=True)
    (repo / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    (repo / "package.json").write_text('{"name":"root"}\n', encoding="utf-8")
    (repo / "frontend" / "package.json").write_text('{"name":"frontend"}\n', encoding="utf-8")
    uow = InMemoryPersistenceUnitOfWork()
    await setup_test_repo(repo, uow, "missing-deps-project")
    worktree = tmp_path / "candidate"
    await run(["git", "worktree", "add", "--detach", str(worktree), "HEAD"], repo)

    await WorktreeManager(repo, uow=uow)._link_installed_node_dependencies(worktree)

    assert not (worktree / "node_modules").exists()
    assert not (worktree / "frontend" / "node_modules").exists()


@pytest.mark.asyncio
async def test_worktree_replaces_stale_node_modules_symlink_when_lockfile_differs(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    frontend = repo / "frontend"
    frontend.mkdir(parents=True)
    (repo / ".gitignore").write_text("node_modules/\n.minime/\n", encoding="utf-8")
    (frontend / "package.json").write_text('{"name":"frontend","dependencies":{"old":"1.0.0"}}\n', encoding="utf-8")
    (frontend / "package-lock.json").write_text('{"lockfileVersion":3,"packages":{"old":"1.0.0"}}\n', encoding="utf-8")
    (frontend / "node_modules" / "old-pkg").mkdir(parents=True)

    uow = InMemoryPersistenceUnitOfWork()
    await setup_test_repo(repo, uow, "stale-deps-project")

    worktree = tmp_path / "candidate"
    await run(["git", "worktree", "add", "--detach", str(worktree), "HEAD"], repo)
    # Simulate an existing stale symlink pointing to the base repo's outdated node_modules
    (worktree / "frontend" / "node_modules").symlink_to(
        (frontend / "node_modules").resolve(), target_is_directory=True
    )
    # Candidate worktree advances package-lock.json with a new dependency (e.g. chart.js)
    (worktree / "frontend" / "package.json").write_text(
        '{"name":"frontend","dependencies":{"old":"1.0.0","chart.js":"4.6.3"}}\n', encoding="utf-8"
    )
    (worktree / "frontend" / "package-lock.json").write_text(
        '{"lockfileVersion":3,"packages":{"old":"1.0.0","chart.js":"4.6.3"}}\n', encoding="utf-8"
    )

    npm_calls: list[Path] = []

    async def fake_npm_ci(self, staging_dir: Path) -> None:
        npm_calls.append(staging_dir)
        (staging_dir / "node_modules" / "chart.js").mkdir(parents=True)

    monkeypatch.setattr(WorktreeManager, "_run_npm_ci", fake_npm_ci)

    manager = WorktreeManager(repo, uow=uow)
    await manager._link_installed_node_dependencies(worktree)

    assert len(npm_calls) == 1
    assert (worktree / "frontend" / "node_modules").is_symlink()
    assert (worktree / "frontend" / "node_modules" / "chart.js").is_dir()
    assert not (worktree / "frontend" / "node_modules" / "old-pkg").exists()

    # Second call or second worktree with the same lockfile reuses the cache without re-running npm ci
    worktree_2 = tmp_path / "candidate-2"
    await run(["git", "worktree", "add", "--detach", str(worktree_2), "HEAD"], repo)
    (worktree_2 / "frontend" / "package.json").write_text(
        '{"name":"frontend","dependencies":{"old":"1.0.0","chart.js":"4.6.3"}}\n', encoding="utf-8"
    )
    (worktree_2 / "frontend" / "package-lock.json").write_text(
        '{"lockfileVersion":3,"packages":{"old":"1.0.0","chart.js":"4.6.3"}}\n', encoding="utf-8"
    )
    await manager._link_installed_node_dependencies(worktree_2)

    assert len(npm_calls) == 1
    assert (worktree_2 / "frontend" / "node_modules" / "chart.js").is_dir()
    assert await manager._git(["status", "--porcelain", "--untracked-files=all", "--", "frontend/node_modules"], cwd=worktree) == ""


@pytest.mark.asyncio
async def test_documentation_worktree_persists_run_ownership_before_return(tmp_path):
    from minime.domain.enums import OrchestrationStage, WorktreeCreationState
    from minime.domain.models import OrchestrationRun

    repo = tmp_path / "repo"
    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow, "doc-project", repo, repo / ".minime" / "worktrees",
        canonical_repository_identity="github.com/org/doc-project",
    )
    run_record = OrchestrationRun(
        run_id="doc-run-517",
        project_id="doc-project",
        change_name="issue-517-worktree-recovery-test-isolation",
        base_sha="main",
        current_stage=OrchestrationStage.DOC_CLOSING,
    )
    uow.orchestration_runs.save(run_record)
    manager = WorktreeManager(repo, uow=uow)
    original_git = manager._git

    async def no_remote_fetch(args, **kwargs):
        if args[:2] == ["fetch", "origin"]:
            raise RuntimeError("network disabled in focused worktree test")
        return await original_git(args, **kwargs)

    manager._git = no_remote_fetch
    info = await manager.create_documentation_worktree(
        project_id="doc-project",
        issue_number=517,
        issue_title="Worktree Recovery Test Isolation",
        change_name=run_record.change_name,
        run_id=run_record.run_id,
    )

    owner = uow.orchestration_worktree_ownerships.get_by_canonical_path(str(info.path.resolve()))
    assert owner is not None
    assert owner.project_id == run_record.project_id
    assert owner.run_id == run_record.run_id
    assert owner.job_id == run_record.run_id
    assert owner.change_name == run_record.change_name
    assert owner.branch == info.branch_name
    assert owner.creation_state == WorktreeCreationState.CREATED
    assert (info.path / ".minime_worktree_ownership.json").is_file()
    assert (info.path / ".agents" / "skills" / "openspec-sync-specs" / "SKILL.md").is_file()
    assert (info.path / ".agents" / "skills" / "openspec-archive-change" / "SKILL.md").is_file()

    # Reusing an existing documentation worktree must also hydrate missing canonical skills
    import shutil
    shutil.rmtree(info.path / ".agents")
    reused = await manager.create_documentation_worktree(
        project_id="doc-project",
        issue_number=517,
        issue_title="Worktree Recovery Test Isolation",
        change_name=run_record.change_name,
        run_id=run_record.run_id,
        reuse_existing=True,
    )
    assert reused.path == info.path
    assert (reused.path / ".agents" / "skills" / "openspec-sync-specs" / "SKILL.md").is_file()
    assert (reused.path / ".agents" / "skills" / "openspec-archive-change" / "SKILL.md").is_file()


@pytest.mark.asyncio
async def test_documentation_worktree_hydrates_only_candidate_openspec_change(tmp_path):
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun

    repo = tmp_path / "repo"
    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow, "doc-hydrate-project", repo, repo / ".minime" / "worktrees",
        canonical_repository_identity="github.com/org/doc-hydrate-project",
    )
    change_name = "issue-518-native-doc-hydration"
    run_record = OrchestrationRun(
        run_id="doc-run-518", project_id="doc-hydrate-project", change_name=change_name,
        base_sha="main", current_stage=OrchestrationStage.DOC_CLOSING,
    )
    uow.orchestration_runs.save(run_record)
    candidate = tmp_path / "candidate"
    await run(["git", "worktree", "add", "--detach", str(candidate), "HEAD"], repo)
    change_dir = candidate / "openspec" / "changes" / change_name
    change_dir.mkdir(parents=True)
    (change_dir / "proposal.md").write_text("proposal\n", encoding="utf-8")
    (candidate / "unrelated.txt").write_text("must not transfer\n", encoding="utf-8")
    await run(["git", "add", f"openspec/changes/{change_name}/proposal.md"], candidate)
    await run(["git", "commit", "-m", "candidate openspec change"], candidate)

    manager = WorktreeManager(repo, uow=uow)
    info = await manager.create_documentation_worktree(
        project_id="doc-hydrate-project", issue_number=518,
        issue_title="Native doc hydration", change_name=change_name,
        run_id=run_record.run_id, source_worktree_path=candidate,
    )

    assert (info.path / "openspec" / "changes" / change_name / "proposal.md").read_text() == "proposal\n"
    assert not (info.path / "unrelated.txt").exists()


@pytest.mark.asyncio
async def test_legacy_documentation_worktree_requires_matching_invocation_to_adopt(tmp_path):
    import json

    from minime.domain.enums import OrchestrationStage, WorktreeCreationState
    from minime.domain.models import OrchestrationRun, OrchestrationStageEvent

    repo = tmp_path / "repo"
    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow, "legacy-doc-project", repo, repo / ".minime" / "worktrees",
        canonical_repository_identity="github.com/org/legacy-doc-project",
    )
    run_record = OrchestrationRun(
        run_id="legacy-doc-run-517",
        project_id="legacy-doc-project",
        change_name="issue-517-worktree-recovery-test-isolation",
        base_sha="main",
        current_stage=OrchestrationStage.DOC_CLOSING,
    )
    uow.orchestration_runs.save(run_record)
    manager = WorktreeManager(repo, uow=uow)
    branch = manager.format_documentation_branch_name(517, "Worktree Recovery Test Isolation")
    path = repo / ".minime" / "worktrees" / branch
    await run(["git", "worktree", "add", "-b", branch, str(path), "main"], repo)
    head = (await manager._git(["rev-parse", "HEAD"], cwd=path)).strip()
    candidate = {
        "run_id": run_record.run_id,
        "stage": "ARCHIVE",
        "worktree": str(path.resolve()),
        "branch": branch,
        "generation": int(run_record.current_generation or 0),
        "candidate_sha": head,
    }
    (path / ".minime_worktree_ownership.json").write_text(
        json.dumps({
            "worktree_id": f"wt-{run_record.run_id}",
            "project_id": run_record.project_id,
            "job_id": run_record.run_id,
            "run_id": run_record.run_id,
            "change_name": run_record.change_name,
            "canonical_worktree_path": str(path.resolve()),
            "branch": branch,
                "source_repository_identity": uow.project_managed_repository_bindings.get_by_project_id(
                    run_record.project_id
                ).canonical_repository_identity,
            "source_base_sha": head,
        }),
        encoding="utf-8",
    )
    uow.orchestration_stage_events.save(OrchestrationStageEvent(
        run_id=run_record.run_id,
        from_stage=OrchestrationStage.DOC_CLOSING,
        to_stage=OrchestrationStage.DOC_CLOSING,
        event_type="STAGE_INVOCATION_STARTED",
        evidence_references={
            "attempt_id": "legacy-attempt",
            "claim_key": f"stage-invocation:{run_record.run_id}:ARCHIVE:old-fingerprint",
            "candidate": candidate,
        },
    ))
    uow.commit()

    info = await manager.create_documentation_worktree(
        project_id=run_record.project_id,
        issue_number=517,
        issue_title="Worktree Recovery Test Isolation",
        change_name=run_record.change_name,
        run_id=run_record.run_id,
    )
    owner = uow.orchestration_worktree_ownerships.get_by_canonical_path(str(info.path.resolve()))
    assert owner is not None
    assert owner.creation_state == WorktreeCreationState.CREATED
    assert owner.run_id == run_record.run_id
    assert info.path == path
    assert (path / ".minime_worktree_ownership.json").is_file()


@pytest.mark.asyncio
async def test_legacy_documentation_worktree_without_invocation_evidence_is_preserved(tmp_path):
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import OrchestrationRun

    repo = tmp_path / "repo"
    uow = InMemoryPersistenceUnitOfWork()
    setup_managed_repository_fixture(
        uow, "unproven-doc-project", repo, repo / ".minime" / "worktrees",
        canonical_repository_identity="github.com/org/unproven-doc-project",
    )
    run_record = OrchestrationRun(
        run_id="unproven-doc-run-517",
        project_id="unproven-doc-project",
        change_name="issue-517-worktree-recovery-test-isolation",
        base_sha="main",
        current_stage=OrchestrationStage.DOC_CLOSING,
    )
    uow.orchestration_runs.save(run_record)
    manager = WorktreeManager(repo, uow=uow)
    branch = manager.format_documentation_branch_name(517, "Worktree Recovery Test Isolation")
    path = repo / ".minime" / "worktrees" / branch
    await run(["git", "worktree", "add", "-b", branch, str(path), "main"], repo)
    preserved_file = path / "unverified.txt"
    preserved_file.write_text("preserve this directory\n", encoding="utf-8")
    original_git = manager._git

    async def no_remote_fetch(args, **kwargs):
        if args[:2] == ["fetch", "origin"]:
            raise RuntimeError("network disabled in fail-closed worktree test")
        return await original_git(args, **kwargs)

    manager._git = no_remote_fetch
    with pytest.raises(RuntimeError, match="identity is absent or ambiguous"):
        await manager.create_documentation_worktree(
            project_id=run_record.project_id,
            issue_number=517,
            issue_title="Worktree Recovery Test Isolation",
            change_name=run_record.change_name,
            run_id=run_record.run_id,
        )

    assert preserved_file.read_text(encoding="utf-8") == "preserve this directory\n"
    assert uow.orchestration_worktree_ownerships.get_by_canonical_path(str(path.resolve())) is None


@pytest.mark.asyncio
async def test_cleanup_worktree_refuses_dirty_worktree_without_deleting_it(tmp_path):
    repo = tmp_path / "repo"
    uow = InMemoryPersistenceUnitOfWork()
    await setup_test_repo(repo, uow, "job-rec-proj")
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import Job, OrchestrationRun, utc_now

    uow.jobs.save(
        Job(
            job_id="job-recovery",
            project_id="job-rec-proj",
            change_name="010-change",
            implementer_role="codex",
        )
    )
    uow.orchestration_runs.save(
        OrchestrationRun(
            run_id="run-rec",
            active_job_id="job-recovery",
            project_id="job-rec-proj",
            change_name="010-change",
            base_sha="main",
            current_stage=OrchestrationStage.IMPLEMENTING,
            resumable_stage=OrchestrationStage.IMPLEMENTING,
            is_active=True,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
    )

    manager = WorktreeManager(repo, uow=uow)
    info = await manager.create_worktree(
        "job-recovery", "010-change", "main", project_id="job-rec-proj", run_id="run-rec"
    )
    (info.path / "README.md").write_text("recovered\n", encoding="utf-8")
    (info.path / "new.py").write_text("candidate = True\n", encoding="utf-8")
    git_commands: list[list[str]] = []
    original_git = manager._git

    async def recording_git(args, **kwargs):
        git_commands.append(args)
        return await original_git(args, **kwargs)

    manager._git = recording_git

    res = await manager.cleanup_worktree("job-recovery", project_id="job-rec-proj")
    from minime.domain.enums import ExternalOutcome, ExternalReasonCode

    assert res.outcome == ExternalOutcome.FAILURE
    assert res.reason_code == ExternalReasonCode.POLICY_DENIED

    assert info.path.exists()
    assert (info.path / "README.md").read_text(encoding="utf-8") == "recovered\n"
    assert (info.path / "new.py").read_text(encoding="utf-8") == "candidate = True\n"
    assert (
        (await _git_output(["git", "branch", "--show-current"], info.path))
        .strip()
        .startswith("minime/010-change-job-recovery")
    )
    assert all("--force" not in args for args in git_commands)


@pytest.mark.asyncio
async def test_remove_clean_worktree_removes_clean_managed_worktree(tmp_path):
    repo = tmp_path / "repo"
    uow = InMemoryPersistenceUnitOfWork()
    await setup_test_repo(repo, uow, "job-clean-proj")
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import Job, OrchestrationRun, utc_now

    uow.jobs.save(
        Job(
            job_id="job-clean",
            project_id="job-clean-proj",
            change_name="010-change",
            implementer_role="codex",
        )
    )
    uow.orchestration_runs.save(
        OrchestrationRun(
            run_id="run-clean",
            active_job_id="job-clean",
            project_id="job-clean-proj",
            change_name="010-change",
            base_sha="main",
            current_stage=OrchestrationStage.IMPLEMENTING,
            resumable_stage=OrchestrationStage.IMPLEMENTING,
            is_active=True,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
    )

    manager = WorktreeManager(repo, uow=uow)
    info = await manager.create_worktree(
        "job-clean", "010-change", "main", project_id="job-clean-proj", run_id="run-clean"
    )

    await manager.remove_clean_worktree("job-clean", project_id="job-clean-proj")

    assert not info.path.exists()


@pytest.mark.asyncio
async def test_production_push_uses_repository_root_after_worktree_cleanup(tmp_path):
    """A finalized candidate remains pushable after its managed worktree is removed."""
    import json

    repo = tmp_path / "repo"
    remote = tmp_path / "remote.git"
    uow = InMemoryPersistenceUnitOfWork()
    await setup_test_repo(repo, uow, "job-push-proj")
    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import Job, OrchestrationRun, utc_now

    uow.jobs.save(
        Job(
            job_id="job-push",
            project_id="job-push-proj",
            change_name="008-autonomous-change-orchestration",
            implementer_role="codex",
        )
    )
    uow.orchestration_runs.save(
        OrchestrationRun(
            run_id="run-push",
            active_job_id="job-push",
            project_id="job-push-proj",
            change_name="008-autonomous-change-orchestration",
            base_sha="main",
            current_stage=OrchestrationStage.IMPLEMENTING,
            resumable_stage=OrchestrationStage.IMPLEMENTING,
            is_active=True,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
    )
    await run(["git", "init", "--bare", str(remote)], repo)
    await run(["git", "remote", "set-url", "origin", str(remote)], repo)
    binding = uow.project_managed_repository_bindings.get_by_project_id("job-push-proj")
    binding.canonical_repository_identity = str(remote.resolve())
    uow.project_managed_repository_bindings.save(binding)
    (repo / ".minime-managed-project.json").write_text(
        json.dumps(
            {"project_id": "job-push-proj", "canonical_repository_identity": str(remote.resolve())}
        ),
        encoding="utf-8",
    )

    manager = WorktreeManager(repo, uow=uow)
    info = await manager.create_worktree(
        "job-push",
        "008-autonomous-change-orchestration",
        "main",
        project_id="job-push-proj",
        run_id="run-push",
    )
    (info.path / "candidate.py").write_text("candidate = True\n", encoding="utf-8")
    await run(["git", "add", "candidate.py"], info.path)
    await run(["git", "commit", "-m", "candidate"], info.path)
    candidate_sha = (await _git_output(["git", "rev-parse", "HEAD"], info.path)).strip()
    await manager.cleanup_worktree("job-push", project_id="job-push-proj")
    assert not info.path.exists()

    assert GitHubAdapter().push_branch(
        worktree_path=str(repo),
        remote="origin",
        branch="minime/008-autonomous-change-orchestration",
        candidate_sha=candidate_sha,
    )
    remote_sha = (
        await _git_output(
            [
                "git",
                "ls-remote",
                "--heads",
                str(remote),
                "refs/heads/minime/008-autonomous-change-orchestration",
            ],
            repo,
        )
    ).split()[0]
    assert remote_sha == candidate_sha


@pytest.mark.asyncio
async def test_remote_branch_head_uses_registered_repo_not_process_cwd(tmp_path, monkeypatch):
    """Remote reconciliation must resolve origin from the registered repo root."""
    repo_a = tmp_path / "repo-a"
    repo_b = tmp_path / "repo-b"
    remote_a = tmp_path / "remote-a.git"
    remote_b = tmp_path / "remote-b.git"

    for repo, remote, marker in (
        (repo_a, remote_a, "A"),
        (repo_b, remote_b, "B"),
    ):
        repo.mkdir()
        await run(["git", "init", "-b", "main"], repo)
        await run(["git", "config", "user.email", "test@example.com"], repo)
        await run(["git", "config", "user.name", "Test User"], repo)
        (repo / "marker.txt").write_text(f"{marker}\n", encoding="utf-8")
        await run(["git", "add", "marker.txt"], repo)
        await run(["git", "commit", "-m", f"initial {marker}"], repo)
        await run(["git", "init", "--bare", str(remote)], repo)
        await run(["git", "remote", "add", "origin", str(remote)], repo)
        await run(["git", "push", "origin", "main"], repo)

    sha_a = (await _git_output(["git", "rev-parse", "HEAD"], repo_a)).strip()
    sha_b = (await _git_output(["git", "rev-parse", "HEAD"], repo_b)).strip()
    assert sha_a != sha_b

    monkeypatch.chdir(repo_b)
    observed = GitHubAdapter().get_remote_branch_head(
        repository=str(repo_a), branch="main", remote="origin"
    )
    observed_sha = observed.data if hasattr(observed, "data") else observed
    assert observed_sha == sha_a
    assert observed_sha != sha_b


async def _git_output(cmd: list[str], cwd: Path) -> str:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    assert proc.returncode == 0, (stdout.decode(), stderr.decode())
    return stdout.decode()


@pytest.mark.asyncio
@pytest.mark.skipif(not AgentProcessConfinement.is_host_confinement_available(), reason="CLI runner requires host confinement")
async def test_cli_implementer_runner_redacts_output_and_times_out(tmp_path):
    output_runner = CliImplementerRunner(
        [
            sys.executable,
            "-c",
            "print('token=secret123'); import sys; print('api_key=hidden', file=sys.stderr)",
        ]
    )
    result = await output_runner.run(tmp_path, "prompt", timeout_seconds=5)

    assert result.exit_code == 0
    assert any("[REDACTED]" in line for line in result.stdout)
    assert any("[REDACTED]" in line for line in result.stderr)

    timeout_runner = CliImplementerRunner([sys.executable, "-c", "import time; time.sleep(10)"])
    timeout_result = await timeout_runner.run(tmp_path, "prompt", timeout_seconds=1)

    assert timeout_result.timed_out is True
    assert timeout_result.exit_code != 0


def test_configured_cli_profiles_build_generic_implementer_and_reviewer_vectors():
    config = AppConfig(
        providers={
            "codex": ProviderConfig(
                command="codex",
                roles=["implementer", "reviewer"],
                invocation={
                    "implementer": CliInvocationConfig(
                        args=["exec", "-", "--sandbox", "workspace-write"]
                    ),
                    "reviewer": CliInvocationConfig(args=["exec", "-", "--sandbox", "read-only"]),
                },
            ),
            "future-cli": ProviderConfig(
                command="future",
                roles=["implementer"],
                invocation={"implementer": CliInvocationConfig(args=["run", "--headless"])},
            ),
        }
    )

    implementer = runner_for_implementer("codex", config)
    reviewer = runner_for_reviewer("codex", config)
    future = runner_for_implementer("future-cli", config)

    assert isinstance(implementer, CliImplementerRunner)
    assert implementer.command == ["codex", "exec", "-", "--sandbox", "workspace-write"]
    assert isinstance(reviewer, CliReviewerRunner)
    assert reviewer.command == ["codex", "exec", "-", "--sandbox", "read-only"]
    assert future.command == ["future", "run", "--headless"]


def test_known_headless_cli_contracts_are_configured():
    config = load_config("config/minime.yaml")

    assert runner_for_implementer("codex", config).command == [
        "codex",
        "exec",
        "-",
        "--approve-for-me",
        "--ephemeral",
    ]
    assert runner_for_implementer("antigravity", config).command == [
        "agy",
        "--mode",
        "accept-edits",
        "--dangerously-skip-permissions",
        "--print-timeout",
        "1h",
        "--print={prompt}",
    ]
    assert runner_for_reviewer("antigravity", config).command == [
        "agy",
        "--mode",
        "plan",
        "--dangerously-skip-permissions",
        "--print-timeout",
        "1h",
        "--print={prompt}",
    ]


@pytest.mark.asyncio
@pytest.mark.skipif(not AgentProcessConfinement.is_host_confinement_available(), reason="CLI runner requires host confinement")
async def test_cli_runner_bounds_sanitized_output(tmp_path):
    output_runner = CliImplementerRunner(
        [sys.executable, "-c", "print('token=secret123'); print('x' * 5000)"]
    )
    result = await output_runner.run(tmp_path, "prompt", timeout_seconds=5)

    assert len(result.stdout) == 2
    assert "secret123" not in result.stdout[0]
    assert len(result.stdout[1]) == output_runner.MAX_LINE_CHARS


@pytest.mark.asyncio
async def test_worktree_excludes_untracked_agent_capabilities_without_hiding_tracked_ones(tmp_path):
    from unittest.mock import MagicMock
    from minime.services.worktree_manager import WorktreeManager

    repo = tmp_path / "repo"
    repo.mkdir()
    await _git_output(["git", "init", "-b", "main"], repo)
    await _git_output(["git", "config", "user.name", "Test"], repo)
    await _git_output(["git", "config", "user.email", "t@e.com"], repo)
    (repo / "README.md").write_text("# Repo\n", encoding="utf-8")
    await _git_output(["git", "add", "README.md"], repo)
    await _git_output(["git", "commit", "-m", "init"], repo)

    wt_mgr = WorktreeManager(project_root=repo, uow=MagicMock())
    await wt_mgr._ensure_generated_cache_excludes(repo)

    (repo / ".agent" / "workflows").mkdir(parents=True)
    (repo / ".agent" / "workflows" / "opsx-verify.md").write_text("# verify\n", encoding="utf-8")
    (repo / ".agents" / "skills" / "openspec-verify-change").mkdir(parents=True)
    (repo / ".agents" / "skills" / "openspec-verify-change" / "SKILL.md").write_text("# skill\n", encoding="utf-8")

    status = (await _git_output(["git", "status", "--porcelain"], repo)).strip()
    assert status == ""
