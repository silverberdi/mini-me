"""Opt-in private Issue 817 proof against two real GitHub repositories.

This script is intentionally not part of CI. It requires explicit repository,
issue, and isolated PostgreSQL environment variables and a GitHub token.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from minime.api import app as app_module
from minime.cli import main as cli_main
from minime.db.models import OrchestrationRunModel
from minime.db.session import DatabaseSessionManager
from minime.services.agent_confinement import AgentProcessConfinement
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator

from tests.test_issue_815_apply_verify_scheduler_e2e import (
    _configure_private_fetch_refs,
    _executor_config,
    _prepare_projects,
    _profiles,
)
from tests.test_issue_817_closure_scheduler_e2e import (
    _assert_database_target_817,
    _controlled_executor,
    _enable_closure_workflows,
)


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"missing required environment variable: {name}")
    return value


def _gh(repo: str, *args: str) -> str:
    result = subprocess.run(
        ["gh", "api", f"repos/{repo}/{'/'.join(args)}" if args else f"repos/{repo}"],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def _protect(repo: str) -> None:
    payload = {
        "required_status_checks": None,
        "enforce_admins": True,
        "required_pull_request_reviews": {
            "dismiss_stale_reviews": False,
            "require_code_owner_reviews": False,
            "required_approving_review_count": 1,
        },
        "restrictions": None,
    }
    try:
        subprocess.run(
            ["gh", "api", "-X", "PUT", f"repos/{repo}/branches/main/protection", "--input", "-"],
            input=json.dumps(payload),
            check=True,
            text=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "unknown GitHub error").strip()
        raise RuntimeError(
            "Real Issue 817 proof requires private repositories with branch protection "
            f"enabled for required PR approval; GitHub rejected protection for {repo}: {detail}"
        ) from exc


def _unprotect(repo: str) -> None:
    subprocess.run(
        ["gh", "api", "-X", "DELETE", f"repos/{repo}/branches/main/protection"],
        check=False,
        capture_output=True,
        text=True,
    )


def _approve(repo: str, pr_number: int) -> None:
    subprocess.run(
        [
            "gh",
            "api",
            "-X",
            "POST",
            f"repos/{repo}/pulls/{pr_number}/reviews",
            "-f",
            "event=APPROVE",
            "-f",
            "body=Private Issue 817 closure proof approval",
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def main() -> None:
    if os.environ.get("MINIME_ISSUE_817_REAL_GITHUB") != "1":
        raise SystemExit("set MINIME_ISSUE_817_REAL_GITHUB=1 to authorize real GitHub mutations")

    db = DatabaseSessionManager(_env("MINIME_TEST_DATABASE_URL"))
    _assert_database_target_817(db)
    nonce = uuid4().hex
    project_ids = (f"issue817-real-a-{nonce}", f"issue817-real-b-{nonce}")
    repos = (_env("MINIME_ISSUE_815_REPO_A"), _env("MINIME_ISSUE_815_REPO_B"))
    issue_numbers = (int(_env("MINIME_ISSUE_817_REAL_ISSUE_A")), int(_env("MINIME_ISSUE_817_REAL_ISSUE_B")))
    fixture_root = Path(tempfile.mkdtemp(prefix=f"mini-me-issue817-real-{nonce}-"))
    roots = {
        project_ids[0]: fixture_root / "repo-private-a",
        project_ids[1]: fixture_root / "repo-private-b",
    }
    runtime_root = Path(f"/tmp/mini-me-issue817-real-{nonce}")
    runtime_root.mkdir(mode=0o700, exist_ok=True)
    os.environ["MINIME_RUNTIME_ROOT"] = str(runtime_root)
    protected = False
    try:
        with db.session() as session:
            for project_id, repo in zip(project_ids, repos, strict=True):
                run = session.scalars(
                    select(OrchestrationRunModel).where(OrchestrationRunModel.project_id == project_id)
                ).first()
                assert run is None
        for root, repo in zip(roots.values(), repos, strict=True):
            subprocess.run(["git", "clone", "--quiet", f"https://github.com/{repo}.git", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "credential.helper", "!gh auth git-credential"], check=True)
        _configure_private_fetch_refs(type("M", (), {"setenv": staticmethod(os.environ.__setitem__)})(), roots)
        _prepare_projects(db, project_ids, roots)
        for project_id, repo in zip(project_ids, repos, strict=True):
            with db.session() as session:
                from minime.db.repository import PostgresPersistenceUnitOfWork

                uow = PostgresPersistenceUnitOfWork(session)
                project = uow.projects.get_by_id(project_id)
                project.agent_profiles = _profiles("issue817-real-effective-account")
                project.provider_connections = {
                    responsibility: {
                        "provider_id": "github",
                        "auth_mode": "environment_app",
                        "repository_url": repo,
                    }
                    for responsibility in ("tickets", "git_pr")
                }
                project.execution_policy = {"is_executor": True, "rotation_enabled": True}
                uow.projects.save(project)
                session.commit()
        _enable_closure_workflows(db, project_ids)

        code = _controlled_executor(
            nonce=nonce,
            source_change=Path(__file__).parents[1] / "openspec/changes/issue-817-cierre-multiproyecto",
            log_root=runtime_root,
            issue_number=issue_numbers[0],
        )
        import minime.services.agent_runner as agent_runner_module

        config = _executor_config(code)
        original_runner = agent_runner_module.CliAgentRunner.for_project_profiles
        agent_runner_module.load_config = lambda: config
        config_value = config
        agent_runner_module.CliAgentRunner.for_project_profiles = classmethod(
            lambda cls, profiles, *, config=None, capacity_service=None, **kwargs: original_runner(
                profiles, config=config or config_value, capacity_service=None
            )
        )
        AgentProcessConfinement.codex_auth_source = staticmethod(lambda _env=None: None)
        app_module.github_adapter_registry.start()

        observer_error: list[BaseException] = []
        observed: dict[str, object] = {"a_pr2": None, "b_closed": False}

        def observe_and_release_a() -> None:
            nonlocal protected
            try:
                deadline = time.time() + 300
                while time.time() < deadline:
                    with db.session() as session:
                        a_run = session.scalars(
                            select(OrchestrationRunModel).where(
                                OrchestrationRunModel.project_id == project_ids[0]
                            )
                        ).first()
                        if a_run and a_run.stop_details.get("pr1_number") and not protected:
                            _protect(repos[0])
                            protected = True
                        if a_run and a_run.stop_details.get("pr2_number"):
                            observed["a_pr2"] = int(a_run.stop_details["pr2_number"])
                    b_issue = json.loads(_gh(repos[1], "issues", str(issue_numbers[1])))
                    observed["b_closed"] = b_issue.get("state") == "closed"
                    if observed["a_pr2"] and observed["b_closed"]:
                        a_state = json.loads(
                            _gh(repos[0], "pulls", str(observed["a_pr2"]))
                        )
                        assert a_state.get("state") == "open", "A PR2 did not remain pending"
                        _approve(repos[0], int(observed["a_pr2"]))
                        _unprotect(repos[0])
                        protected = False
                        return
                    time.sleep(2)
                raise AssertionError("A PR2 was not pending while B closed")
            except BaseException as exc:
                observer_error.append(exc)

        observer = threading.Thread(target=observe_and_release_a, daemon=True)
        observer.start()
        cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=600)
        observer.join(timeout=10)
        assert not observer_error, observer_error
        assert observed["a_pr2"] and observed["b_closed"]
        with db.session() as session:
            runs = session.scalars(
                select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))
            ).all()
            assert len(runs) == 2
            assert all(str(run.current_stage) == "COMPLETED" and not run.is_active for run in runs)
            for run in runs:
                assert run.stop_details.get("pr1_number")
                assert run.stop_details.get("pr2_number")
            print(
                "ISSUE_817_REAL_EVIDENCE",
                json.dumps(
                    {
                        run.project_id: {
                            "run": run.id,
                            "pr1": run.stop_details["pr1_number"],
                            "pr2": run.stop_details["pr2_number"],
                            "issue": issue_numbers[0] if run.project_id == project_ids[0] else issue_numbers[1],
                        }
                        for run in runs
                    },
                    sort_keys=True,
                ),
            )
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
    finally:
        if protected:
            _unprotect(repos[0])
        app_module.github_adapter_registry.close_all()
        with db.session() as session:
            from sqlalchemy import text

            session.execute(text("delete from orchestration_stage_events where run_id in (select id from orchestration_runs where project_id like 'issue817-real-%')"))
            session.execute(text("delete from recovery_claims where claim_key like 'dispatch:issue817-real-%' or claim_key like 'project:issue817-real-%'"))
            session.execute(text("delete from orchestration_runs where project_id like 'issue817-real-%'"))
            session.execute(text("delete from project_managed_repository_bindings where project_id like 'issue817-real-%'"))
            session.execute(text("delete from projects where id like 'issue817-real-%'"))
            session.commit()
        shutil.rmtree(fixture_root, ignore_errors=True)
        shutil.rmtree(runtime_root, ignore_errors=True)


if __name__ == "__main__":
    main()
