"""Private real-scheduler evidence for Issue 818 Explore concurrency."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import delete, make_url, or_, select, text

from minime.cli import main as cli_main
from minime.config import AppConfig, CliInvocationConfig, ProviderConfig
from minime.db.models import (
    OrchestrationRunModel,
    OrchestrationStageEventModel,
    ProjectManagedRepositoryBindingModel,
    ProjectModel,
    RecoveryClaimModel,
)
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.db.session import DatabaseSessionManager
from minime.domain.models import Project, ProjectManagedRepositoryBinding
from minime.services.agent_runner import CliAgentRunner
from minime.services.agent_confinement import AgentProcessConfinement
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher


_REQUIRED_ENV = (
    "MINIME_TEST_DATABASE_URL",
    "MINIME_ISSUE_818_DATABASE_NAME",
    "MINIME_ISSUE_818_REPO_A",
    "MINIME_ISSUE_818_REPO_B",
    "MINIME_ISSUE_818_WORKTREE_A",
    "MINIME_ISSUE_818_WORKTREE_B",
    "MINIME_ISSUE_818_EXPECTED_ISSUE_A",
    "MINIME_ISSUE_818_EXPECTED_ISSUE_B",
)
pytestmark = pytest.mark.skipif(
    not all(os.environ.get(name) for name in _REQUIRED_ENV),
    reason="Issue 818 private scheduler fixture environment is required",
)


_EXECUTOR = """\
root="$PWD"
marker="$root/.minime-issue-818-explore-progress"
printf '%s\\n' 'Explore CLI produced a persisted project-local progress marker' > "$marker"
if printf '%s' "$root" | grep -F "$MINIME_ISSUE_818_A_WORKTREE_TOKEN" >/dev/null \
    && [ "${MINIME_ISSUE_818_BLOCK_A:-0}" = "1" ]; then
    deadline=$(( $(date +%s) + 45 ))
    while [ ! -f "$MINIME_ISSUE_818_RELEASE_FILE" ] && [ "$(date +%s)" -lt "$deadline" ]; do
        sleep 0.05
    done
    [ -f "$MINIME_ISSUE_818_RELEASE_FILE" ] || exit 1
fi
printf '%s\\n' 'HUMAN_REQUIRED'
printf '%s\\n' '```json'
printf '%s\\n' '{"question":"Confirm the Explore context before Propose.","options":[],"requires_human_authorization":true,"requires_free_text":true}'
printf '%s\\n' '```'
"""


def _github_connections(repository: str) -> dict[str, dict[str, str]]:
    return {
        responsibility: {
            "provider_id": "github",
            "auth_mode": "environment_app",
            "repository_url": repository,
        }
        for responsibility in ("tickets", "git_pr")
    }


def _executor_config(executor_code: str) -> AppConfig:
    invocation = {
        "implementer": CliInvocationConfig(
            args=["-c", executor_code, "{prompt}"], prompt_transport="argument"
        ),
        "reviewer": CliInvocationConfig(
            args=["-c", executor_code, "{prompt}"], prompt_transport="argument"
        ),
    }
    return AppConfig(
        providers={
            "codex": ProviderConfig(
                type="cli",
                command="/bin/sh",
                enabled=True,
                roles=["implementer", "reviewer"],
                invocation=invocation,
            )
        }
    )


def _profiles() -> dict[str, dict[str, str]]:
    return {
        profile: {
            "agent_id": "codex",
            "provider_id": "codex",
            "harness_id": "codex",
            "model_id": "issue-818-deterministic-cli",
            "effort": "minimal",
            "workflows": ["$openspec-explore"],
            "skills": ["openspec-explore"],
        }
        for profile in ("thinking", "execution", "independent_review", "fallback")
    }


def _prepare_projects(manager: DatabaseSessionManager, project_ids: tuple[str, str], roots: dict[str, Path]) -> None:
    repositories = {
        project_ids[0]: os.environ["MINIME_ISSUE_818_REPO_A"],
        project_ids[1]: os.environ["MINIME_ISSUE_818_REPO_B"],
    }
    with manager.session() as session:
        uow = PostgresPersistenceUnitOfWork(session)
        for project_id in project_ids:
            repository = repositories[project_id]
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name=project_id,
                    repository=repository,
                    provider_connections=_github_connections(repository),
                    agent_profiles=_profiles(),
                    execution_policy={"is_executor": True},
                )
            )
            root = roots[project_id]
            uow.project_managed_repository_bindings.save(
                ProjectManagedRepositoryBinding(
                    project_id=project_id,
                    canonical_repository_identity=f"github.com/{repository}",
                    managed_repository_root=str(root),
                    worktree_parent_dir=str(root / ".minime-worktrees"),
                )
            )
        session.commit()


def _cleanup_projects(manager: DatabaseSessionManager, project_ids: tuple[str, str], roots: dict[str, Path]) -> None:
    for root in roots.values():
        (root / ".minime-issue-818-explore-progress").unlink(missing_ok=True)
        for marker in root.glob(".minime-worktrees/*/.minime-issue-818-explore-progress"):
            marker.unlink(missing_ok=True)
    with manager.session() as session:
        run_ids = session.scalars(
            select(OrchestrationRunModel.id).where(OrchestrationRunModel.project_id.in_(project_ids))
        ).all()
        session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(run_ids)))
        session.execute(
            delete(RecoveryClaimModel).where(
                or_(
                    RecoveryClaimModel.claim_key.in_(
                        [DurableSequentialDispatcher.project_claim_key(pid) for pid in project_ids]
                    ),
                    *[RecoveryClaimModel.claim_key.like(f"dispatch:{pid}:%") for pid in project_ids],
                )
            )
        )
        session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectManagedRepositoryBindingModel).where(ProjectManagedRepositoryBindingModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))
        session.commit()


def _assert_database_target(manager: DatabaseSessionManager) -> None:
    expected = os.environ["MINIME_ISSUE_818_DATABASE_NAME"]
    parsed = make_url(os.environ["MINIME_TEST_DATABASE_URL"])
    assert parsed.host in {"127.0.0.1", "localhost"}
    assert parsed.database == expected == "minime_818_test"
    with manager.session() as session:
        assert session.execute(text("select current_database()")).scalar_one() == expected


def _install_executor(
    monkeypatch: pytest.MonkeyPatch,
    roots: dict[str, Path],
    release: Path,
    *,
    block_a: bool,
) -> AppConfig:
    release.unlink(missing_ok=True)
    runtime_root = release.parent / "issue-818-runtime"
    runtime_root.mkdir(mode=0o700, exist_ok=True)
    os.chmod(runtime_root, 0o700)
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setattr(AgentProcessConfinement, "codex_auth_source", staticmethod(lambda _env=None: None))
    monkeypatch.setenv(
        "MINIME_ISSUE_818_A_WORKTREE_TOKEN",
        f"request-{os.environ['MINIME_ISSUE_818_EXPECTED_ISSUE_A']}-",
    )
    monkeypatch.setenv("MINIME_ISSUE_818_RELEASE_FILE", str(release))
    monkeypatch.setenv("MINIME_ISSUE_818_BLOCK_A", "1" if block_a else "0")
    config = _executor_config(_EXECUTOR)
    import minime.services.agent_runner as agent_runner_module

    monkeypatch.setattr(agent_runner_module, "load_config", lambda: config)
    original = CliAgentRunner.for_project_profiles

    def configured_runner(cls, project_profiles, *, config=None, capacity_service=None):
        return original(
            project_profiles,
            config=config or config_value,
            capacity_service=None,
        )

    config_value = config
    monkeypatch.setattr(CliAgentRunner, "for_project_profiles", classmethod(configured_runner))
    return config


def _stage_process_events(session, run_ids: list[str]) -> dict[str, OrchestrationStageEventModel]:
    events = session.scalars(
        select(OrchestrationStageEventModel)
        .where(OrchestrationStageEventModel.run_id.in_(run_ids))
        .where(OrchestrationStageEventModel.event_type == "STAGE_INVOCATION_PROCESS_STARTED")
    ).all()
    return {event.run_id: event for event in events}


def test_real_scheduler_explore_b_progresses_before_a_is_released(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    database_url = os.environ["MINIME_TEST_DATABASE_URL"]
    manager = DatabaseSessionManager(database_url)
    _assert_database_target(manager)
    project_ids = ("issue754-fixture-a", "issue754-fixture-b")
    roots = {
        project_ids[0]: Path(os.environ["MINIME_ISSUE_818_WORKTREE_A"]),
        project_ids[1]: Path(os.environ["MINIME_ISSUE_818_WORKTREE_B"]),
    }
    release = tmp_path / "release-a-explore"
    _install_executor(monkeypatch, roots, release, block_a=True)
    _prepare_projects(manager, project_ids, roots)
    observed = threading.Event()
    failure: list[BaseException] = []
    snapshots: list[dict[str, object]] = []

    try:
        def observe_b_progress() -> None:
            deadline = time.time() + 120
            while time.time() < deadline:
                with manager.session() as session:
                    runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
                    by_project = {run.project_id: run for run in runs}
                    events = _stage_process_events(session, [run.id for run in runs]) if len(by_project) == 2 else {}
                    snapshots.append(
                        {
                            "runs": {
                                run.project_id: {
                                    "stage": run.current_stage,
                                    "gate": run.human_gate,
                                    "active": run.is_active,
                                }
                                for run in runs
                            },
                            "events": len(events) if len(by_project) == 2 else 0,
                        }
                    )
                    if len(by_project) == 2:
                        b_run = by_project[project_ids[1]]
                        b_events = session.scalars(
                            select(OrchestrationStageEventModel).where(
                                OrchestrationStageEventModel.run_id == b_run.id
                            )
                        ).all()
                        b_starts = [
                            event for event in b_events if event.event_type == "STAGE_INVOCATION_STARTED"
                        ]
                        if not b_starts:
                            time.sleep(0.1)
                            continue
                        b_start = b_starts[0]
                        if (
                            by_project[project_ids[0]].current_stage == "EXPLORING"
                            and b_run.current_stage == "EXPLORING"
                            and b_run.human_gate == "NEEDS_HUMAN"
                            and b_run.id in events
                            and events[b_run.id].evidence_references.get("process_identity", {}).get("status") == "AVAILABLE"
                        ):
                            observed.set()
                            release.touch()
                            return
                time.sleep(0.1)
            failure.append(
                AssertionError(
                    f"B did not persist Explore progress before the 120s deadline; last={snapshots[-1:] }"
                )
            )
            release.touch()

        monitor = threading.Thread(target=observe_b_progress, daemon=True)
        monitor.start()
        for _ in range(3):
            cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=1)
        monitor.join(timeout=125)
        assert not failure, failure
        assert observed.is_set(), "B Explore progress was not observed before releasing A"
        with manager.session() as session:
            runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
            assert {run.project_id for run in runs} == set(project_ids)
            assert all(run.current_stage == "EXPLORING" and run.human_gate == "NEEDS_HUMAN" for run in runs)
            events = _stage_process_events(session, [run.id for run in runs])
            assert set(events) == {run.id for run in runs}
            for run in runs:
                start = next(event for event in session.scalars(select(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id == run.id)).all() if event.event_type == "STAGE_INVOCATION_STARTED")
                worktree = Path(start.evidence_references["candidate"]["worktree"])
                assert worktree.is_relative_to(roots[run.project_id].resolve())
                assert worktree.exists()
            print(
                "ISSUE_818_EVIDENCE "
                "A=issue754-fixture-a B=issue754-fixture-b "
                f"runs={len(runs)} process_events={len(events)} explore_starts={len(runs)} "
                "stage=EXPLORING gate=NEEDS_HUMAN"
            )
    finally:
        release.touch()
        _cleanup_projects(manager, project_ids, roots)


def test_real_scheduler_keeps_human_gate_project_isolated_from_b(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    database_url = os.environ["MINIME_TEST_DATABASE_URL"]
    manager = DatabaseSessionManager(database_url)
    _assert_database_target(manager)
    project_ids = ("issue754-fixture-a", "issue754-fixture-b")
    roots = {
        project_ids[0]: Path(os.environ["MINIME_ISSUE_818_WORKTREE_A"]),
        project_ids[1]: Path(os.environ["MINIME_ISSUE_818_WORKTREE_B"]),
    }
    release = tmp_path / "unused-release-a-explore"
    _install_executor(monkeypatch, roots, release, block_a=False)
    _prepare_projects(manager, project_ids, roots)
    try:
        for _ in range(3):
            cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=1)
        deadline = time.time() + 120
        while time.time() < deadline:
            with manager.session() as session:
                runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
                if len(runs) == 2 and all(run.current_stage == "EXPLORING" and run.human_gate == "NEEDS_HUMAN" for run in runs):
                    assert {run.project_id for run in runs} == set(project_ids)
                    assert all(run.is_active for run in runs)
                    break
            time.sleep(0.1)
        else:
            raise AssertionError("Both projects did not reach independent Explore human gates")
    finally:
        _cleanup_projects(manager, project_ids, roots)
