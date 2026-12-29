"""Private scheduler-entry proof for Issue 798 shared-resource capacity.

The GitHub boundary is controlled in-process and the native worker is stopped
at StageDelivery.  This exercises the real scheduler and worker admission path
without invoking an agent CLI or a model provider.
"""

from __future__ import annotations

import os
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import delete, or_, select, text

from minime.api import app as app_module
from minime.cli import main as cli_main
from minime.db.models import (
    OrchestrationRunModel,
    OrchestrationStageEventModel,
    ProjectManagedRepositoryBindingModel,
    ProjectModel,
    RecoveryClaimModel,
)
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.db.session import DatabaseSessionManager
from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
from minime.domain.models import ExternalActionResult, Project, ProjectManagedRepositoryBinding
from minime.services.agent_runner import CliAgentRunner
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher, StageDelivery
from minime.services.github_adapter_registry import GitHubAdapterRegistry

pytestmark = pytest.mark.skipif(
    not os.environ.get("MINIME_TEST_DATABASE_URL"),
    reason="MINIME_TEST_DATABASE_URL is required for the private PostgreSQL proof",
)


def _connections(repository: str) -> dict[str, dict[str, str]]:
    return {
        responsibility: {
            "provider_id": "github",
            "auth_mode": "environment_app",
            "repository_url": repository,
        }
        for responsibility in ("tickets", "git_pr")
    }


def _issue(number: int, created_at: str) -> dict[str, object]:
    return {
        "number": number,
        "title": f"Issue {number}",
        "state": "open",
        "created_at": created_at,
        "labels": [],
        "body": "",
    }


class _ControlledGitHub:
    def __init__(self, issues: list[dict[str, object]]) -> None:
        self.issues = issues

    def list_issues(self, _repository: str, state: str = "open", limit: int | None = None):
        assert state == "open"
        items = self.issues if limit is None else self.issues[:limit]
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="issue-798-controlled-github",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=items,
        )

    def close(self) -> None:
        pass


def _git_repo(root: Path) -> None:
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "issue798@test.invalid"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Issue 798 Test"], check=True)
    (root / "README.md").write_text("controlled issue-798 repository\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "fixture"], check=True)


class _ControlledRunner:
    def provider_for_role(self, _role: str) -> str:
        return "issue-798-controlled-boundary"


def test_real_scheduler_records_shared_resource_wait_and_independent_progress(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
):
    database_url = os.environ["MINIME_TEST_DATABASE_URL"]
    manager = DatabaseSessionManager(database_url)
    with manager.session() as session:
        assert session.execute(text("select current_database()")).scalar_one()

    suffix = uuid4().hex
    project_ids = tuple(f"issue798-scheduler-{suffix}-{name}" for name in ("a", "b", "c"))
    repositories = {project_id: f"private/issue798-{name}" for project_id, name in zip(project_ids, "abc")}
    roots = {project_id: tmp_path / name for project_id, name in zip(project_ids, "abc")}
    for root in roots.values():
        _git_repo(root)

    issue_sets = {
        project_ids[0]: [_issue(1, "2026-01-01T00:00:00Z"), _issue(2, "2026-01-02T00:00:00Z")],
        project_ids[1]: [_issue(11, "2026-01-01T00:00:00Z"), _issue(12, "2026-01-02T00:00:00Z")],
        project_ids[2]: [_issue(21, "2026-01-01T00:00:00Z")],
    }
    adapters = {
        repository: _ControlledGitHub(issue_sets[project_id])
        for project_id, repository in repositories.items()
    }

    with manager.session() as session:
        uow = PostgresPersistenceUnitOfWork(session)
        for project_id in project_ids:
            resource = "r1" if project_id != project_ids[2] else "r2"
            uow.projects.save(Project(
                project_id=project_id,
                display_name=project_id,
                repository=repositories[project_id],
                provider_connections=_connections(repositories[project_id]),
                execution_policy={
                    "is_executor": True,
                    "shared_capacity_resource": resource,
                    "shared_capacity_limit": 1,
                },
            ))
            uow.project_managed_repository_bindings.save(ProjectManagedRepositoryBinding(
                project_id=project_id,
                canonical_repository_identity=f"github.com/{repositories[project_id]}",
                managed_repository_root=str(roots[project_id]),
                worktree_parent_dir=str(roots[project_id] / ".minime-worktrees"),
            ))
        session.commit()

    original_start = StageDelivery.start
    arrivals: list[str] = []
    a_started = threading.Event()
    c_started = threading.Event()
    release_a = threading.Event()
    release_c = threading.Event()
    monitor_failure: list[BaseException] = []

    @contextmanager
    def fake_acquire(_registry: GitHubAdapterRegistry, _project: Project, responsibility: str):
        assert responsibility in {"tickets", "git_pr"}
        yield adapters[_project.provider_connections[responsibility]["repository_url"]]

    def controlled_profiles(cls, *_args, **_kwargs):
        return _ControlledRunner()

    def controlled_start(self, lease):
        if self.run.project_id != project_ids[0]:
            assert a_started.wait(30), "A did not reach the durable delivery boundary first"
        result = original_start(self, lease)
        if not result:
            return False
        arrivals.append(self.run.project_id)
        if self.run.project_id == project_ids[0]:
            a_started.set()
            assert release_a.wait(30), "A boundary was not released"
        elif self.run.project_id == project_ids[2]:
            c_started.set()
            assert release_c.wait(30), "C boundary was not released"
        self.dispatcher.release(self.lease)
        self.session.commit()
        self.close()
        return False

    monkeypatch.setattr(GitHubAdapterRegistry, "acquire", fake_acquire)
    monkeypatch.setattr(CliAgentRunner, "for_project_profiles", classmethod(controlled_profiles))
    monkeypatch.setattr(StageDelivery, "start", controlled_start)
    test_manager = DatabaseSessionManager(database_url)
    monkeypatch.setattr(cli_main, "db_manager", test_manager)
    monkeypatch.setattr(app_module, "db_manager", test_manager)

    def inspect_boundaries() -> None:
        try:
            assert a_started.wait(45), "A did not reach the scheduler delivery boundary"
            assert c_started.wait(45), "C did not advance through its independent resource"
            with manager.session() as session:
                runs = session.scalars(
                    select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))
                ).all()
                by_project = {run.project_id: run for run in runs}
                assert set(by_project) == set(project_ids)
                assert {
                    by_project[project_ids[0]].stop_details["issue_number"],
                    by_project[project_ids[1]].stop_details["issue_number"],
                } == {1, 11}
                assert by_project[project_ids[2]].stop_details["issue_number"] == 21
                events = session.scalars(
                    select(OrchestrationStageEventModel).where(
                        OrchestrationStageEventModel.run_id.in_([run.id for run in runs])
                    )
                ).all()
                assert any(
                    event.evidence_references.get("reason") == "shared_resource_capacity"
                    and event.run_id == by_project[project_ids[1]].id
                    for event in events
                )
                assert arrivals.index(project_ids[0]) < arrivals.index(project_ids[2])
                assert project_ids[1] not in arrivals
            release_a.set()
            release_c.set()
        except BaseException as exc:
            monitor_failure.append(exc)
            release_a.set()
            release_c.set()

    monitor = threading.Thread(target=inspect_boundaries, daemon=True)
    try:
        monitor.start()
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        monitor.join(timeout=45)
        assert not monitor.is_alive(), "scheduler boundary monitor did not finish"
        assert not monitor_failure, monitor_failure
        arrival_count = len(arrivals)
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        assert len(arrivals) == arrival_count
        with manager.session() as session:
            run_counts = {
                project_id: len(session.scalars(
                    select(OrchestrationRunModel).where(OrchestrationRunModel.project_id == project_id)
                ).all())
                for project_id in project_ids
            }
            assert run_counts == dict.fromkeys(project_ids, 1)
    finally:
        release_a.set()
        release_c.set()
        monitor.join(timeout=45)
        with manager.session() as session:
            run_ids = session.scalars(
                select(OrchestrationRunModel.id).where(OrchestrationRunModel.project_id.in_(project_ids))
            ).all()
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(run_ids)))
            session.execute(delete(RecoveryClaimModel).where(or_(
                RecoveryClaimModel.claim_key.in_([DurableSequentialDispatcher.project_claim_key(pid) for pid in project_ids]),
                *[RecoveryClaimModel.claim_key.like(f"dispatch:{pid}:%") for pid in project_ids],
            )))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids)))
            session.execute(delete(ProjectManagedRepositoryBindingModel).where(ProjectManagedRepositoryBindingModel.project_id.in_(project_ids)))
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))
            session.commit()
        app_module.github_adapter_registry.close_all()
