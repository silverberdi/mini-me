from __future__ import annotations

import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import (
    OperatorActionStatus,
    OperatorActionType,
    OrchestrationStage,
    WorktreeCreationState,
)
from minime.domain.models import (
    OperatorActionRecord,
    OrchestrationRun,
    OrchestrationWorktreeOwnership,
    Project,
    ProjectManagedRepositoryBinding,
)
from minime.services.candidate_manifest import (
    inspect_worktree_content_and_pycache,
    purge_transient_generated_artifacts,
)
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.watchdog_service import WatchdogObservationService
from minime.services.worktree_manager import WorktreeManager

DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="MINIME_TEST_DATABASE_URL must point to the disposable PostgreSQL test database",
)


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo_with_worktree(base_dir: Path) -> tuple[Path, Path, str]:
    repo = base_dir / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "qa@minime.local")
    _git(repo, "config", "user.name", "Mini Me QA")
    (repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "test_app.py").write_text(
        "from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    _git(repo, "add", "app.py", "test_app.py")
    _git(repo, "commit", "-m", "initial")

    wt = base_dir / "wt"
    _git(repo, "worktree", "add", "-b", "request-838-qa", str(wt), "main")
    _git(wt, "config", "user.email", "qa@minime.local")
    _git(wt, "config", "user.name", "Mini Me QA")
    head_sha = _git(wt, "rev-parse", "HEAD")
    return repo, wt, head_sha


def _seed_pg_run(
    session_factory: Any,
    *,
    project_id: str,
    run_id: str,
    repo_root: Path,
    worktree_path: Path,
    head_sha: str,
    stop_details: dict | None = None,
) -> None:
    session = session_factory()
    try:
        uow = PostgresPersistenceUnitOfWork(session)
        uow.projects.save(
            Project(
                project_id=project_id,
                display_name="QA Pycache Recovery",
                repository="silverberdi/mini-me-qa",
            )
        )
        uow.project_managed_repository_bindings.save(
            ProjectManagedRepositoryBinding(
                project_id=project_id,
                canonical_repository_identity="silverberdi/mini-me-qa",
                managed_repository_root=str(repo_root),
                worktree_parent_dir=str(worktree_path.parent),
                default_branch="main",
            )
        )
        run = OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name="issue-838-qa",
            base_sha=head_sha,
            current_stage=OrchestrationStage.RUNNING_TESTS,
            current_candidate_sha=None,
            current_generation=1,
            is_active=True,
            stop_details=stop_details or {},
        )
        uow.orchestration_runs.save(run)
        uow.orchestration_worktree_ownerships.save(
            OrchestrationWorktreeOwnership(
                job_id=f"job-{run_id}",
                run_id=run_id,
                project_id=project_id,
                change_name="issue-838-qa",
                source_repository_identity="silverberdi/mini-me-qa",
                source_base_sha=head_sha,
                canonical_worktree_path=str(worktree_path),
                branch="request-838-qa",
                creation_state=WorktreeCreationState.CREATED,
            )
        )
        uow.commit()
    finally:
        session.close()


def _cleanup_pg(engine: Any, project_id: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM watchdog_diagnoses WHERE project_id = :pid"), {"pid": project_id})
        conn.execute(text("DELETE FROM orchestration_worktree_ownerships WHERE project_id = :pid"), {"pid": project_id})
        conn.execute(text("DELETE FROM orchestration_runs WHERE project_id = :pid"), {"pid": project_id})
        conn.execute(text("DELETE FROM project_managed_repository_bindings WHERE project_id = :pid"), {"pid": project_id})
        conn.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": project_id})


class _ControlledVerifyAgent:
    """Controlled executable at the provider boundary (zero model consumption)."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def run(self, **kwargs):
        self.calls.append(str(kwargs.get("stage") or "VERIFY"))
        return SimpleNamespace(
            exit_code=0,
            final_response_status="COMPLETE",
            final_response="Verify passed",
            provider_used="controlled-qa",
            profile_used="qa",
            model_used="controlled-qa",
            timed_out=False,
            output_truncated=False,
        )


@pytest.mark.asyncio
async def test_targeted_purge_rejects_symlinks_and_outside_paths(tmp_path: Path):
    _, wt, _ = _init_repo_with_worktree(tmp_path)
    cache_dir = wt / "__pycache__"
    cache_dir.mkdir()
    pyc = cache_dir / "app.cpython-314.pyc"
    pyc.write_bytes(b"bytecode")
    outside = tmp_path / "outside.pyc"
    outside.write_bytes(b"secret")
    link = cache_dir / "evil.cpython-314.pyc"
    link.symlink_to(outside)

    with pytest.raises(ValueError, match="symlink_detected"):
        purge_transient_generated_artifacts(wt, target_paths=["__pycache__/evil.cpython-314.pyc"])
    assert pyc.exists()
    assert outside.exists()

    purged = purge_transient_generated_artifacts(wt, target_paths=["__pycache__/app.cpython-314.pyc"])
    assert purged == ["__pycache__/app.cpython-314.pyc"]
    assert not pyc.exists()
    assert link.is_symlink()


@pytest.mark.asyncio
async def test_successful_rescue_and_restart_after_delete_before_cleaned_persist(tmp_path: Path):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id = f"qa-838-{uuid4().hex[:8]}"
    run_id = f"run-838-{uuid4().hex[:8]}"

    @contextmanager
    def uow_factory():
        s = session_factory()
        try:
            yield PostgresPersistenceUnitOfWork(s)
        finally:
            s.close()

    try:
        repo, wt, head_sha = _init_repo_with_worktree(tmp_path)
        # Generate real __pycache__ via python -m compileall inside worktree
        subprocess.run(["python3", "-m", "compileall", "-q", str(wt / "app.py")], check=True)
        snap = inspect_worktree_content_and_pycache(wt)
        assert snap["only_untracked_pycache"] is True
        assert snap["cache_paths"]

        _seed_pg_run(
            session_factory,
            project_id=project_id,
            run_id=run_id,
            repo_root=repo,
            worktree_path=wt,
            head_sha=head_sha,
            stop_details={
                "test_evidence": "command: pytest test_app.py\nexit_code: 0\nstdout:\n1 passed in 0.01s\n",
                "test_worktree_path": snap["worktree_path"],
                "test_head_sha": snap["head_sha"],
                "test_index_tree_sha": snap["index_tree_sha"],
                "test_content_digest": snap["content_digest"],
            },
        )

        # 1) Interrupt AFTER deleting verified cache, BEFORE persisting CLEANED
        class _CrashAfterDelete(RuntimeError):
            pass

        with uow_factory() as uow1:
            run1 = uow1.orchestration_runs.get_by_id(run_id)
            coord1 = NativeOrchestrationCoordinator(
                uow_factory=uow_factory,
                github_adapter=SimpleNamespace(),
                ticket_adapter=SimpleNamespace(),
                worktree_manager=WorktreeManager(project_root=repo, uow=uow1),
                agent_runner=_ControlledVerifyAgent(),
                watchdog_mechanical_remediation=True,
            )
            with pytest.raises(_CrashAfterDelete):
                await coord1.recover_post_test_pycache(
                    uow1,
                    run1,
                    wt,
                    pre_cleaned_persist_hook=lambda: (_ for _ in ()).throw(_CrashAfterDelete("simulated crash")),
                )

        # Confirm cache is gone, CLEANING_STARTED persisted, CLEANED NOT persisted, no recuperado yet
        with uow_factory() as uow_check:
            run_mid = uow_check.orchestration_runs.get_by_id(run_id)
            assert run_mid.stop_details["pycache_recovery"]["status"] == "CLEANING_STARTED"
            assert inspect_worktree_content_and_pycache(wt)["clean"] is True
            assert uow_check.watchdog.list_diagnoses(project_id=project_id, run_id=run_id) == []

        # 2) Restart with a fresh coordinator & session: recognizes CLEANING_STARTED safely and completes rescue
        with uow_factory() as uow2:
            run2 = uow2.orchestration_runs.get_by_id(run_id)
            coord2 = NativeOrchestrationCoordinator(
                uow_factory=uow_factory,
                github_adapter=SimpleNamespace(),
                ticket_adapter=SimpleNamespace(),
                worktree_manager=WorktreeManager(project_root=repo, uow=uow2),
                agent_runner=_ControlledVerifyAgent(),
                watchdog_mechanical_remediation=True,
            )
            res = await coord2.recover_post_test_pycache(uow2, run2, wt)
            assert res["status"] == "CLEANED"
            assert res["recovered_from_interruption"] is True

            # Re-enter normal RUNNING_TESTS -> freeze -> VERIFYING path without re-running pytest
            await coord2._ensure_candidate_commit(wt, 838)
            candidate_sha = await coord2._get_git_head_sha(wt)
            assert candidate_sha == head_sha
            run2.current_candidate_sha = candidate_sha
            run2.candidate_sha = candidate_sha
            coord2._update_stage(uow2, run2, OrchestrationStage.VERIFYING)
            rec = dict(run2.stop_details["pycache_recovery"])
            rec["status"] = "RECOVERED"
            rec["post_rescue_candidate_sha"] = candidate_sha
            run2.stop_details["pycache_recovery"] = rec
            uow2.orchestration_runs.save(run2)
            WatchdogObservationService.record_pycache_recovery_diagnosis(
                uow2,
                run2,
                pre_rescue_head_sha=head_sha,
                post_rescue_candidate_sha=candidate_sha,
                outcome="recuperado",
                reason="Rescate completado tras interrupción entre borrado y CLEANED.",
                verified_paths=res["purged_paths"],
            )
            # Repeated observation must not duplicate Mejora Continua record
            WatchdogObservationService.record_pycache_recovery_diagnosis(
                uow2,
                run2,
                pre_rescue_head_sha=head_sha,
                post_rescue_candidate_sha=candidate_sha,
                outcome="recuperado",
                reason="Observación repetida.",
                verified_paths=res["purged_paths"],
            )
            uow2.commit()

            diagnoses = uow2.watchdog.list_diagnoses(
                project_id=project_id, run_id=run_id, suggestions_only=True
            )
            assert len(diagnoses) == 1
            assert diagnoses[0]["action_result"]["outcome"] == "recuperado"
            assert diagnoses[0]["evidence"]["pre_rescue_head_sha"] == head_sha
            assert diagnoses[0]["evidence"]["post_rescue_candidate_sha"] == candidate_sha
    finally:
        _cleanup_pg(engine, project_id)


@pytest.mark.asyncio
async def test_same_head_different_content_and_tracked_dirty_refuse_cleanup(tmp_path: Path):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id = f"qa-838-diff-{uuid4().hex[:8]}"
    run_id = f"run-838-diff-{uuid4().hex[:8]}"

    @contextmanager
    def uow_factory():
        s = session_factory()
        try:
            yield PostgresPersistenceUnitOfWork(s)
        finally:
            s.close()

    try:
        repo, wt, head_sha = _init_repo_with_worktree(tmp_path)
        subprocess.run(["python3", "-m", "compileall", "-q", str(wt / "app.py")], check=True)
        snap = inspect_worktree_content_and_pycache(wt)

        _seed_pg_run(
            session_factory,
            project_id=project_id,
            run_id=run_id,
            repo_root=repo,
            worktree_path=wt,
            head_sha=head_sha,
            stop_details={
                "test_evidence": "exit_code: 0\n1 passed\n",
                "test_worktree_path": snap["worktree_path"],
                "test_head_sha": snap["head_sha"],
                "test_index_tree_sha": snap["index_tree_sha"],
                "test_content_digest": snap["content_digest"],
            },
        )

        # Modify tracked file without moving HEAD
        (wt / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
        assert _git(wt, "rev-parse", "HEAD") == head_sha

        with uow_factory() as uow:
            run = uow.orchestration_runs.get_by_id(run_id)
            coord = NativeOrchestrationCoordinator(
                uow_factory=uow_factory,
                github_adapter=SimpleNamespace(),
                ticket_adapter=SimpleNamespace(),
                worktree_manager=WorktreeManager(project_root=repo, uow=uow),
                agent_runner=_ControlledVerifyAgent(),
                watchdog_mechanical_remediation=True,
            )
            res = await coord.recover_post_test_pycache(uow, run, wt)
            assert res["status"] == "BLOCKED"
            assert res["outcome"] == "bloqueado"
            # Cache must NOT have been deleted
            assert any((wt / p).exists() for p in snap["cache_paths"])
            assert uow.orchestration_runs.get_by_id(run_id).current_stage == OrchestrationStage.RUNNING_TESTS
    finally:
        _cleanup_pg(engine, project_id)


@pytest.mark.asyncio
async def test_concurrent_workers_and_fencing_loss_and_cache_reappearance(tmp_path: Path):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id = f"qa-838-conc-{uuid4().hex[:8]}"
    run_id = f"run-838-conc-{uuid4().hex[:8]}"

    @contextmanager
    def uow_factory():
        s = session_factory()
        try:
            yield PostgresPersistenceUnitOfWork(s)
        finally:
            s.close()

    try:
        repo, wt, head_sha = _init_repo_with_worktree(tmp_path)
        subprocess.run(["python3", "-m", "compileall", "-q", str(wt / "app.py")], check=True)
        snap = inspect_worktree_content_and_pycache(wt)

        _seed_pg_run(
            session_factory,
            project_id=project_id,
            run_id=run_id,
            repo_root=repo,
            worktree_path=wt,
            head_sha=head_sha,
            stop_details={
                "test_evidence": "exit_code: 0\n1 passed\n",
                "test_worktree_path": snap["worktree_path"],
                "test_head_sha": snap["head_sha"],
                "test_index_tree_sha": snap["index_tree_sha"],
                "test_content_digest": snap["content_digest"],
            },
        )

        # 1) Worker A holds claim -> Worker B must get CONTENDED and not touch cache
        claim_key = f"watchdog-pycache-recovery:{run_id}:RUNNING_TESTS:1"
        with uow_factory() as uow_a:
            held = uow_a.claims.acquire_or_reacquire(
                claim_key=claim_key, owner_instance_id="worker-a", lease_seconds=120
            )
            assert held is not None
            uow_a.commit()

        with uow_factory() as uow_b:
            run_b = uow_b.orchestration_runs.get_by_id(run_id)
            coord_b = NativeOrchestrationCoordinator(
                uow_factory=uow_factory,
                github_adapter=SimpleNamespace(),
                ticket_adapter=SimpleNamespace(),
                worktree_manager=WorktreeManager(project_root=repo, uow=uow_b),
                agent_runner=_ControlledVerifyAgent(),
                watchdog_mechanical_remediation=True,
            )
            res_b = await coord_b.recover_post_test_pycache(uow_b, run_b, wt)
            assert res_b["status"] == "CONTENDED"
            assert any((wt / p).exists() for p in snap["cache_paths"])

        with uow_factory() as uow_a_rel:
            uow_a_rel.claims.release_claim(held.claim_key, held.owner_instance_id, held.fence_token)
            uow_a_rel.commit()

        # 2) Cache reappears after CLEANED -> fail-closed without loop
        with uow_factory() as uow_c:
            run_c = uow_c.orchestration_runs.get_by_id(run_id)
            coord_c = NativeOrchestrationCoordinator(
                uow_factory=uow_factory,
                github_adapter=SimpleNamespace(),
                ticket_adapter=SimpleNamespace(),
                worktree_manager=WorktreeManager(project_root=repo, uow=uow_c),
                agent_runner=_ControlledVerifyAgent(),
                watchdog_mechanical_remediation=True,
            )
            res_c = await coord_c.recover_post_test_pycache(uow_c, run_c, wt)
            assert res_c["status"] == "CLEANED"

            # Recreate __pycache__ before freeze
            subprocess.run(["python3", "-m", "compileall", "-q", str(wt / "app.py")], check=True)
            res_loop = await coord_c.recover_post_test_pycache(uow_c, run_c, wt)
            assert res_loop["status"] == "BLOCKED"
            assert "reapareció" in res_loop["reason"]

        # 3) Fencing token loss before delete -> aborts with FENCE_LOST and leaves cache intact
        project_id_fence = f"qa-838-fence-{uuid4().hex[:8]}"
        run_id_fence = f"run-838-fence-{uuid4().hex[:8]}"
        repo_f, wt_f, head_sha_f = _init_repo_with_worktree(tmp_path / "fence_case")
        subprocess.run(["python3", "-m", "compileall", "-q", str(wt_f / "app.py")], check=True)
        snap_f = inspect_worktree_content_and_pycache(wt_f)
        _seed_pg_run(
            session_factory,
            project_id=project_id_fence,
            run_id=run_id_fence,
            repo_root=repo_f,
            worktree_path=wt_f,
            head_sha=head_sha_f,
            stop_details={
                "test_evidence": "exit_code: 0\n1 passed\n",
                "test_worktree_path": snap_f["worktree_path"],
                "test_head_sha": snap_f["head_sha"],
                "test_index_tree_sha": snap_f["index_tree_sha"],
                "test_content_digest": snap_f["content_digest"],
            },
        )
        try:
            with uow_factory() as uow_f:
                run_f = uow_f.orchestration_runs.get_by_id(run_id_fence)
                orig_validate = uow_f.claims.validate_cas
                uow_f.claims.validate_cas = lambda *a, **kw: False
                try:
                    coord_f = NativeOrchestrationCoordinator(
                        uow_factory=uow_factory,
                        github_adapter=SimpleNamespace(),
                        ticket_adapter=SimpleNamespace(),
                        worktree_manager=WorktreeManager(project_root=repo_f, uow=uow_f),
                        agent_runner=_ControlledVerifyAgent(),
                        watchdog_mechanical_remediation=True,
                    )
                    res_f = await coord_f.recover_post_test_pycache(uow_f, run_f, wt_f)
                    assert res_f["status"] == "FENCE_LOST"
                    assert any((wt_f / p).exists() for p in snap_f["cache_paths"])
                finally:
                    uow_f.claims.validate_cas = orig_validate
        finally:
            _cleanup_pg(engine, project_id_fence)
    finally:
        _cleanup_pg(engine, project_id)
