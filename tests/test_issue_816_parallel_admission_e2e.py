"""Real private-fixture scheduler admission proof for Issue 816.

The E2E test reads two private GitHub repositories through the configured
adapter (requiring ``MINIME_ISSUE_816_REPO_*``, ``WORKTREE_*``, and
``EXPECTED_ISSUE_*``), then stops at the durable dispatch boundary before any
agent CLI is invoked.  It accepts any isolated ``*_test`` PostgreSQL database
configured via ``MINIME_TEST_DATABASE_URL`` and fails closed on production
``minime``.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import delete, make_url, or_, select, text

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
from minime.domain.models import Project, ProjectManagedRepositoryBinding
from minime.services.agent_runner import CliAgentRunner
from minime.services.durable_sequential_dispatch import (
    DurableSequentialDispatcher,
    StageDelivery,
)


_REQUIRED_ENV = (
    "MINIME_TEST_DATABASE_URL",
    "MINIME_ISSUE_816_REPO_A",
    "MINIME_ISSUE_816_REPO_B",
    "MINIME_ISSUE_816_WORKTREE_A",
    "MINIME_ISSUE_816_WORKTREE_B",
    "MINIME_ISSUE_816_EXPECTED_ISSUE_A",
    "MINIME_ISSUE_816_EXPECTED_ISSUE_B",
)
_PRIVATE_E2E_SKIP = pytest.mark.skipif(
    not all(os.environ.get(name) for name in _REQUIRED_ENV),
    reason="Issue 816 private scheduler fixture environment is required",
)


def _validate_safe_test_database_url(
    database_url: str,
    expected_database_name: str | None = None,
) -> str:
    parsed = make_url(database_url)
    db_name = (parsed.database or "").strip()
    if not db_name or db_name == "minime" or not db_name.endswith("_test"):
        raise AssertionError(
            f"Refusing unsafe test database '{db_name or '<empty>'}'; expected a '*_test' database."
        )
    if expected_database_name and db_name != expected_database_name:
        raise AssertionError(
            f"Configured database '{db_name}' does not match MINIME_ISSUE_816_DATABASE_NAME='{expected_database_name}'."
        )
    return db_name


def test_validate_safe_test_database_url_rejects_prod_and_accepts_remote_test_db():
    assert (
        _validate_safe_test_database_url(
            "postgresql+psycopg://minime_test_app:secret@192.168.0.194:5432/minime_test"
        )
        == "minime_test"
    )
    with pytest.raises(AssertionError):
        _validate_safe_test_database_url(
            "postgresql+psycopg://minime_app:secret@192.168.0.194:5432/minime"
        )


def _github_connections(repository: str) -> dict[str, dict[str, str]]:
    return {
        responsibility: {
            "provider_id": "github",
            "auth_mode": "environment_app",
            "repository_url": repository,
        }
        for responsibility in ("tickets", "git_pr")
    }


@_PRIVATE_E2E_SKIP
def test_real_scheduler_admits_fifo_per_private_project_without_rotation_or_duplicates(
    monkeypatch: pytest.MonkeyPatch,
):
    database_url = os.environ["MINIME_TEST_DATABASE_URL"]
    expected_database_name = _validate_safe_test_database_url(
        database_url,
        (os.environ.get("MINIME_ISSUE_816_DATABASE_NAME") or "").strip() or None,
    )

    suffix = uuid4().hex
    project_a = f"issue816-e2e-a-{suffix}"
    project_b = f"issue816-e2e-b-{suffix}"
    project_c = f"issue816-e2e-unauthorized-{suffix}"
    project_ids = (project_a, project_b, project_c)
    manager = DatabaseSessionManager(database_url)
    with manager.session() as session:
        assert session.execute(text("select current_database()")).scalar_one() == expected_database_name

    roots = {
        project_a: Path(os.environ["MINIME_ISSUE_816_WORKTREE_A"]),
        project_b: Path(os.environ["MINIME_ISSUE_816_WORKTREE_B"]),
    }
    repositories = {
        project_a: os.environ["MINIME_ISSUE_816_REPO_A"],
        project_b: os.environ["MINIME_ISSUE_816_REPO_B"],
        project_c: os.environ["MINIME_ISSUE_816_REPO_A"],
    }
    arrivals: list[str] = []
    a_retained = threading.Event()
    b_admitted = threading.Event()
    admitted = threading.Event()
    release = threading.Event()
    monitor_failure: list[BaseException] = []
    original_start = StageDelivery.start
    original_profiles = CliAgentRunner.for_project_profiles

    class ControlledRunner:
        def provider_for_role(self, role: str) -> str:
            return "controlled-boundary"

    def controlled_profiles(cls, *_args, **_kwargs):
        return ControlledRunner()

    def hold_after_admission(self, lease):
        result = original_start(self, lease)
        if self.run.project_id == project_a:
            # Release B's remote backlog read only after A's delivery boundary
            # has completed; the independent PostgreSQL inspection below still
            # requires A1 to be ADMITTED before accepting the evidence.
            a_retained.set()
        if result:
            if self.run.project_id == project_b:
                assert a_retained.wait(30), "B1 boundary was observed before A1 was retained"
            arrivals.append(self.run.project_id)
            if self.run.project_id == project_b:
                b_admitted.set()
            if len(arrivals) == 2:
                admitted.set()
            release.wait(30)
            raise RuntimeError("controlled boundary after ADMITTED; no agent CLI invoked")
        return result

    monkeypatch.setattr(CliAgentRunner, "for_project_profiles", classmethod(controlled_profiles))
    monkeypatch.setattr(StageDelivery, "start", hold_after_admission)

    try:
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
                        execution_policy={"is_executor": project_id != project_c},
                    )
                )
                root = roots.get(project_id, roots[project_a].parent / f"{project_c}-repo")
                uow.project_managed_repository_bindings.save(
                    ProjectManagedRepositoryBinding(
                        project_id=project_id,
                        canonical_repository_identity=f"github.com/{repository}",
                        managed_repository_root=str(root),
                        worktree_parent_dir=str(root / ".minime-worktrees"),
                    )
                )
            session.commit()

        def inspect_first_admission() -> None:
            if not admitted.wait(45):
                monitor_failure.append(
                    AssertionError(f"admission boundary not reached; arrivals={arrivals}")
                )
                release.set()
                return
            try:
                with manager.session() as session:
                    runs = session.scalars(
                        select(OrchestrationRunModel).where(
                            OrchestrationRunModel.project_id.in_([project_a, project_b, project_c])
                        )
                    ).all()
                    assert sorted(run.project_id for run in runs) == [project_a, project_b]
                    assert len(runs) == 2
                    assert all(run.current_stage == "ADMITTED" for run in runs)
                    assert a_retained.is_set()
                    assert b_admitted.is_set()
                    assert arrivals.index(project_a) < arrivals.index(project_b)
                    issue_numbers = {
                        run.project_id: (run.stop_details or {}).get("issue_number")
                        for run in runs
                    }
                    assert issue_numbers == {
                        project_a: int(os.environ["MINIME_ISSUE_816_EXPECTED_ISSUE_A"]),
                        project_b: int(os.environ["MINIME_ISSUE_816_EXPECTED_ISSUE_B"]),
                    }
                    print(
                        "ISSUE831_BOUNDARY "
                        f"order={','.join(arrivals)} "
                        f"runs={','.join(f'{run.project_id}:{run.id}:{run.current_stage}' for run in sorted(runs, key=lambda item: item.project_id))} "
                        "external_cli=0 unauthorized_runs=0"
                    )
                    assert not any(run.project_id == project_c for run in runs)
            except BaseException as exc:
                monitor_failure.append(exc)
            finally:
                release.set()

        monitor = threading.Thread(target=inspect_first_admission)
        monitor.start()
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        monitor.join(timeout=45)
        if monitor_failure:
            raise monitor_failure[0]

        # Recreate the scheduler consumer while the admitted Runs and their
        # durable claims remain. No second intake may create A2/B2 or C.
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        with manager.session() as session:
            runs = session.scalars(
                select(OrchestrationRunModel).where(
                    OrchestrationRunModel.project_id.in_([project_a, project_b, project_c])
                )
            ).all()
            assert len(runs) == 2
            assert sorted(run.project_id for run in runs) == [project_a, project_b]
            assert len(arrivals) == 2
            assert set(arrivals) == {project_a, project_b}
    finally:
        release.set()
        CliAgentRunner.for_project_profiles = original_profiles
        with manager.session() as session:
            run_ids = session.scalars(
                select(OrchestrationRunModel.id).where(
                    OrchestrationRunModel.project_id.in_(project_ids)
                )
            ).all()
            session.execute(
                delete(OrchestrationStageEventModel).where(
                    OrchestrationStageEventModel.run_id.in_(run_ids)
                )
            )
            session.execute(
                delete(RecoveryClaimModel).where(
                    or_(
                        RecoveryClaimModel.claim_key.in_(
                            [DurableSequentialDispatcher.project_claim_key(pid) for pid in project_ids]
                        ),
                        *[
                            RecoveryClaimModel.claim_key.like(f"dispatch:{pid}:%")
                            for pid in project_ids
                        ],
                    )
                )
            )
            session.execute(
                delete(OrchestrationRunModel).where(
                    OrchestrationRunModel.project_id.in_(project_ids)
                )
            )
            session.execute(
                delete(ProjectManagedRepositoryBindingModel).where(
                    ProjectManagedRepositoryBindingModel.project_id.in_(project_ids)
                )
            )
            session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))
            session.commit()
        app_module.github_adapter_registry.close_all()
