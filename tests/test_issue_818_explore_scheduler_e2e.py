"""Private real-scheduler evidence for Issue 818 Explore concurrency."""

from __future__ import annotations

import os
import shlex
import threading
import time
from uuid import uuid4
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
marker="$root/__MINIME_ISSUE_818_PROGRESS_MARKER__"
a_waiting="$root/__MINIME_ISSUE_818_A_WAITING_MARKER__"
a_release="$root/__MINIME_ISSUE_818_A_RELEASE_MARKER__"
a_abort="$root/__MINIME_ISSUE_818_A_ABORT_MARKER__"
b_release="$root/__MINIME_ISSUE_818_B_RELEASE_MARKER__"
b_abort="$root/__MINIME_ISSUE_818_B_ABORT_MARKER__"
b_enable="$root/__MINIME_ISSUE_818_B_ENABLE_MARKER__"
printf '%s\\n' 'Explore CLI produced a persisted project-local progress marker' > "$marker"
case "$root" in
  *"$MINIME_ISSUE_818_A_WORKTREE_TOKEN"*)
    printf '%s\\n' 'A Explore executor reached its controlled wait boundary' > "$a_waiting"
    if [ "${MINIME_ISSUE_818_BLOCK_A:-0}" = "1" ]; then
    deadline=$(( $(date +%s) + 45 ))
    while [ ! -f "$a_release" ] && [ ! -f "$a_abort" ] && [ "$(date +%s)" -lt "$deadline" ]; do
        sleep 0.05
    done
    [ ! -f "$a_abort" ] || exit 2
    [ -f "$a_release" ] || exit 1
    fi
    ;;
esac
case "$root" in
  *"$MINIME_ISSUE_818_B_WORKTREE_TOKEN"*)
    rm -f "$marker"
    if [ "${MINIME_ISSUE_818_WAIT_FOR_B_ENABLE:-0}" = "1" ]; then
    deadline=$(( $(date +%s) + 45 ))
    while [ ! -f "$b_enable" ] && [ ! -f "$b_abort" ] && [ "$(date +%s)" -lt "$deadline" ]; do
        sleep 0.05
    done
    [ ! -f "$b_abort" ] || exit 2
    [ -f "$b_enable" ] || exit 1
    fi
    if [ "${MINIME_ISSUE_818_BLOCK_B:-0}" = "1" ]; then
    deadline=$(( $(date +%s) + 45 ))
    while [ ! -f "$b_release" ] && [ ! -f "$b_abort" ] && [ "$(date +%s)" -lt "$deadline" ]; do
        sleep 0.05
    done
    [ ! -f "$b_abort" ] || exit 2
    [ -f "$b_release" ] || exit 1
    fi
    printf '%s\n' 'Explore CLI produced a persisted project-local progress marker' > "$marker"
    ;;
esac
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


def _prepare_projects(manager: DatabaseSessionManager, project_ids: tuple[str, ...], roots: dict[str, Path]) -> None:
    repositories = {
        "issue754-fixture-a": os.environ["MINIME_ISSUE_818_REPO_A"],
        "issue754-fixture-b": os.environ["MINIME_ISSUE_818_REPO_B"],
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
        for worktree in root.glob(".minime-worktrees/*"):
            for marker in worktree.glob(".minime-issue-818-*"):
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
    *,
    block_a: bool,
    block_b: bool,
    marker_nonce: str,
    wait_for_b_enable: bool = False,
) -> dict[str, str]:
    control_root = Path("/tmp/mini-me-issue-818-control")
    control_root.mkdir(mode=0o700, exist_ok=True)
    os.chmod(control_root, 0o700)
    runtime_root = control_root / f"issue-818-runtime-{marker_nonce}"
    runtime_root.mkdir(mode=0o700, exist_ok=True)
    os.chmod(runtime_root, 0o700)
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setattr(AgentProcessConfinement, "codex_auth_source", staticmethod(lambda _env=None: None))
    monkeypatch.setenv("MINIME_ISSUE_818_BLOCK_A", "1" if block_a else "0")
    monkeypatch.setenv("MINIME_ISSUE_818_BLOCK_B", "1" if block_b else "0")
    monkeypatch.setenv("MINIME_ISSUE_818_WAIT_FOR_B_ENABLE", "1" if wait_for_b_enable else "0")
    markers = {
        "progress": f".minime-issue-818-explore-progress-{marker_nonce}",
        "a_waiting": f".minime-issue-818-a-waiting-{marker_nonce}",
        "a_release": f".minime-issue-818-a-release-{marker_nonce}",
        "a_abort": f".minime-issue-818-a-abort-{marker_nonce}",
        "b_release": f".minime-issue-818-b-release-{marker_nonce}",
        "b_abort": f".minime-issue-818-b-abort-{marker_nonce}",
        "b_enable": f".minime-issue-818-b-enable-{marker_nonce}",
    }
    executor_code = _EXECUTOR
    replacements = {
        "${MINIME_ISSUE_818_BLOCK_A:-0}": "1" if block_a else "0",
        "${MINIME_ISSUE_818_BLOCK_B:-0}": "1" if block_b else "0",
        "__MINIME_ISSUE_818_PROGRESS_MARKER__": markers["progress"],
        "__MINIME_ISSUE_818_A_WAITING_MARKER__": markers["a_waiting"],
        "__MINIME_ISSUE_818_A_RELEASE_MARKER__": markers["a_release"],
        "__MINIME_ISSUE_818_A_ABORT_MARKER__": markers["a_abort"],
        "__MINIME_ISSUE_818_B_RELEASE_MARKER__": markers["b_release"],
        "__MINIME_ISSUE_818_B_ABORT_MARKER__": markers["b_abort"],
        "__MINIME_ISSUE_818_B_ENABLE_MARKER__": markers["b_enable"],
        "$MINIME_ISSUE_818_A_WORKTREE_TOKEN": shlex.quote(
            f"request-{os.environ['MINIME_ISSUE_818_EXPECTED_ISSUE_A']}-"
        ),
        "$MINIME_ISSUE_818_B_WORKTREE_TOKEN": shlex.quote(
            f"request-{os.environ['MINIME_ISSUE_818_EXPECTED_ISSUE_B']}-"
        ),
    }
    for source, replacement in replacements.items():
        executor_code = executor_code.replace(source, replacement)
    config = _executor_config(executor_code)
    import minime.services.agent_runner as agent_runner_module

    monkeypatch.setattr(agent_runner_module, "load_config", lambda: config)
    original = CliAgentRunner.for_project_profiles

    def configured_runner(cls, project_profiles, *, config=None, capacity_service=None, **_kwargs):
        return original(
            project_profiles,
            config=config or config_value,
            capacity_service=None,
        )

    config_value = config
    monkeypatch.setattr(CliAgentRunner, "for_project_profiles", classmethod(configured_runner))
    return markers


def _stage_process_events(session, run_ids: list[str]) -> list[OrchestrationStageEventModel]:
    return session.scalars(
        select(OrchestrationStageEventModel)
        .where(OrchestrationStageEventModel.run_id.in_(run_ids))
        .where(OrchestrationStageEventModel.event_type == "STAGE_INVOCATION_PROCESS_STARTED")
    ).all()


def test_real_scheduler_explore_b_progresses_before_a_is_released(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    database_url = os.environ["MINIME_TEST_DATABASE_URL"]
    manager = DatabaseSessionManager(database_url)
    _assert_database_target(manager)
    project_ids = ("issue754-fixture-a", "issue754-fixture-b")
    roots = {
        project_ids[0]: Path(os.environ["MINIME_ISSUE_818_WORKTREE_A"]),
        project_ids[1]: Path(os.environ["MINIME_ISSUE_818_WORKTREE_B"]),
    }
    marker_names = _install_executor(
        monkeypatch,
        roots,
        block_a=True,
        block_b=False,
        marker_nonce=uuid4().hex,
        wait_for_b_enable=True,
    )
    _prepare_projects(manager, project_ids, roots)
    observed = threading.Event()
    failure: list[BaseException] = []
    snapshots: list[dict[str, object]] = []
    a_worktree_ref: Path | None = None

    try:
        def observe_b_progress() -> None:
            nonlocal a_worktree_ref
            deadline = time.time() + 120
            while time.time() < deadline:
                with manager.session() as session:
                    runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
                    by_project = {run.project_id: run for run in runs}
                    events = _stage_process_events(session, [run.id for run in runs]) if len(by_project) == 2 else []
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
                            "events": len(events),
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
                            event
                            for event in b_events
                            if event.event_type == "STAGE_INVOCATION_STARTED"
                            and event.from_stage == "EXPLORING"
                        ]
                        if not b_starts:
                            time.sleep(0.1)
                            continue
                        a_run = by_project[project_ids[0]]
                        a_process_events = [event for event in events if event.run_id == a_run.id]
                        b_process_events = [event for event in events if event.run_id == b_run.id]
                        a_starts = session.scalars(
                            select(OrchestrationStageEventModel).where(
                                OrchestrationStageEventModel.run_id == a_run.id,
                                OrchestrationStageEventModel.event_type == "STAGE_INVOCATION_STARTED",
                                OrchestrationStageEventModel.from_stage == "EXPLORING",
                            )
                        ).all()
                        a_worktree = (
                            Path(a_starts[0].evidence_references["candidate"]["worktree"])
                            if a_starts
                            else None
                        )
                        if a_worktree is not None:
                            a_worktree_ref = a_worktree
                        if (
                            a_worktree is not None
                            and (a_worktree / marker_names["a_waiting"]).is_file()
                            and len(b_starts) == 1
                        ):
                            b_worktree = Path(b_starts[0].evidence_references["candidate"]["worktree"])
                            (b_worktree / marker_names["b_enable"]).touch()
                        if (
                            a_worktree is not None
                            and (a_worktree / marker_names["progress"]).is_file()
                            and (a_worktree / marker_names["a_waiting"]).is_file()
                            and a_run.current_stage == "EXPLORING"
                            and b_run.current_stage == "EXPLORING"
                            and b_run.human_gate == "NEEDS_HUMAN"
                            and len(a_process_events) == 1
                            and len(b_process_events) == 1
                            and len(b_starts) == 1
                            and a_process_events[0].evidence_references.get("process_identity", {}).get("status") == "AVAILABLE"
                            and b_process_events[0].evidence_references.get("process_identity", {}).get("status") == "AVAILABLE"
                        ):
                            b_worktree = Path(b_starts[0].evidence_references["candidate"]["worktree"])
                            if not (b_worktree / marker_names["progress"]).is_file():
                                time.sleep(0.1)
                                continue
                            observed.set()
                            (a_worktree / marker_names["a_release"]).touch()
                            return
                time.sleep(0.1)
            failure.append(
                AssertionError(
                    f"B did not persist Explore progress before the 120s deadline; last={snapshots[-1:] }"
                )
            )
            if a_worktree_ref is not None:
                (a_worktree_ref / marker_names["a_abort"]).touch()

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
            assert len(events) == 2
            assert {event.run_id for event in events} == {run.id for run in runs}
            explore_starts = 0
            for run in runs:
                starts = [
                    event
                    for event in session.scalars(
                        select(OrchestrationStageEventModel).where(
                            OrchestrationStageEventModel.run_id == run.id,
                            OrchestrationStageEventModel.event_type == "STAGE_INVOCATION_STARTED",
                            OrchestrationStageEventModel.from_stage == "EXPLORING",
                        )
                    ).all()
                ]
                assert len(starts) == 1
                start = starts[0]
                explore_starts += 1
                worktree = Path(start.evidence_references["candidate"]["worktree"])
                assert worktree.is_relative_to(roots[run.project_id].resolve())
                assert worktree.exists()
            print(
                "ISSUE_818_EVIDENCE "
                "A=issue754-fixture-a B=issue754-fixture-b "
                f"runs={len(runs)} process_events={len(events)} explore_starts={explore_starts} "
                "stage=EXPLORING gate=NEEDS_HUMAN"
            )
    finally:
        if not observed.is_set() and a_worktree_ref is not None:
            (a_worktree_ref / marker_names["a_abort"]).touch()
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
    marker_names = _install_executor(
        monkeypatch,
        roots,
        block_a=False,
        block_b=False,
        marker_nonce=uuid4().hex,
    )
    _prepare_projects(manager, (project_ids[0],), roots)
    try:
        a_worktree_ref: Path | None = None
        b_worktree_ref: Path | None = None
        completed = False
        for _ in range(3):
            cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=1)
        deadline = time.time() + 120
        while time.time() < deadline:
            with manager.session() as session:
                runs = session.scalars(
                    select(OrchestrationRunModel).where(
                        OrchestrationRunModel.project_id == project_ids[0]
                    )
                ).all()
                if len(runs) == 1:
                    a_run = runs[0]
                    a_starts = session.scalars(
                        select(OrchestrationStageEventModel).where(
                            OrchestrationStageEventModel.run_id == a_run.id,
                            OrchestrationStageEventModel.event_type == "STAGE_INVOCATION_STARTED",
                            OrchestrationStageEventModel.from_stage == "EXPLORING",
                        )
                    ).all()
                    a_worktree = (
                        Path(a_starts[0].evidence_references["candidate"]["worktree"])
                        if len(a_starts) == 1
                        else None
                    )
                    if (
                        a_worktree is not None
                        and (a_worktree / marker_names["a_waiting"]).is_file()
                        and a_run.current_stage == "EXPLORING"
                        and a_run.human_gate == "NEEDS_HUMAN"
                        and len(a_starts) == 1
                    ):
                        a_worktree_ref = a_worktree
                        break
            time.sleep(0.1)
        else:
            raise AssertionError("A did not reach its Explore human gate before B became eligible")

        _prepare_projects(manager, (project_ids[1],), roots)
        for _ in range(3):
            cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=1)

        deadline = time.time() + 120
        while time.time() < deadline:
            with manager.session() as session:
                runs = session.scalars(
                    select(OrchestrationRunModel).where(
                        OrchestrationRunModel.project_id.in_(project_ids)
                    )
                ).all()
                by_project = {run.project_id: run for run in runs}
                if len(by_project) == 2:
                    a_run = by_project[project_ids[0]]
                    b_run = by_project[project_ids[1]]
                    b_starts = session.scalars(
                        select(OrchestrationStageEventModel).where(
                            OrchestrationStageEventModel.run_id == b_run.id,
                            OrchestrationStageEventModel.event_type == "STAGE_INVOCATION_STARTED",
                            OrchestrationStageEventModel.from_stage == "EXPLORING",
                        )
                    ).all()
                    if len(b_starts) == 1:
                        b_worktree_ref = Path(b_starts[0].evidence_references["candidate"]["worktree"])
                        process_events = _stage_process_events(session, [run.id for run in runs])
                        b_process_events = [event for event in process_events if event.run_id == b_run.id]
                        if (
                            a_run.current_stage == "EXPLORING"
                            and a_run.human_gate == "NEEDS_HUMAN"
                            and b_run.current_stage == "EXPLORING"
                            and b_run.human_gate == "NEEDS_HUMAN"
                            and len(b_process_events) == 1
                        ):
                            starts = session.scalars(
                                select(OrchestrationStageEventModel).where(
                                    OrchestrationStageEventModel.run_id.in_([run.id for run in runs]),
                                    OrchestrationStageEventModel.event_type == "STAGE_INVOCATION_STARTED",
                                    OrchestrationStageEventModel.from_stage == "EXPLORING",
                                )
                            ).all()
                            assert len(starts) == 2
                            assert a_run.human_gate == "NEEDS_HUMAN"
                            completed = True
                            break
            time.sleep(0.1)
        else:
            raise AssertionError("B did not advance while A retained its Explore human gate")
    finally:
        if not completed:
            for worktree in (a_worktree_ref, b_worktree_ref):
                if worktree is not None:
                    (worktree / marker_names["b_abort"]).touch()
        _cleanup_projects(manager, project_ids, roots)
