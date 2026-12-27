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
from minime.adapters.github import GitHubAdapter
from minime.cli import main as cli_main
from minime.db.models import OrchestrationRunModel, OrchestrationStageEventModel
from minime.db.session import DatabaseSessionManager
from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
from minime.domain.models import ExternalActionResult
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


def _run_evidence(db: DatabaseSessionManager, project_ids: tuple[str, ...], runtime_root: Path) -> dict:
    evidence = {}
    with db.session() as session:
        for project_id in project_ids:
            run = session.scalars(
                select(OrchestrationRunModel).where(OrchestrationRunModel.project_id == project_id)
            ).first()
            if run is None:
                evidence[project_id] = {"status": "no-run"}
                continue
            last_event = session.scalars(
                select(OrchestrationStageEventModel)
                .where(OrchestrationStageEventModel.run_id == run.id)
                .order_by(OrchestrationStageEventModel.created_at.desc())
            ).first()
            dispatch_events = session.scalars(
                select(OrchestrationStageEventModel)
                .where(
                    OrchestrationStageEventModel.run_id == run.id,
                    OrchestrationStageEventModel.event_type.in_([
                        "DISPATCH_COMMITTED", "DISPATCH_WORKER_ATTACHED", "DISPATCH_RECOVERY_BLOCKED",
                    ]),
                )
                .order_by(OrchestrationStageEventModel.created_at.asc())
            ).all()
            committed = next((event for event in reversed(dispatch_events) if event.event_type == "DISPATCH_COMMITTED"), None)
            attached = next((event for event in reversed(dispatch_events) if event.event_type == "DISPATCH_WORKER_ATTACHED"), None)
            blocked = next((event for event in reversed(dispatch_events) if event.event_type == "DISPATCH_RECOVERY_BLOCKED"), None)
            blocked_refs = blocked.evidence_references or {} if blocked else {}
            fixture_id = "repo-private-b" if "-b-" in project_id else "repo-private-a"
            log_path = runtime_root / f".minime-issue817-invocations-{runtime_root.name.rsplit('-', 1)[-1]}-{fixture_id}.log"
            details = run.stop_details or {}
            evidence[project_id] = {
                "run": run.id,
                "stage": str(run.current_stage),
                "is_active": run.is_active,
                "last_event": last_event.event_type if last_event else None,
                "message": str(details.get("last_error") or details.get("message") or "")[:500],
                "exit_code": (details.get("explore_attempt") or {}).get("exit_code"),
                "explore_status": (details.get("explore_checkpoint") or {}).get("status"),
                "explore_response_sha256": (details.get("explore_checkpoint") or {}).get("response_sha256"),
                "dispatch_committed": {
                    key: (committed.evidence_references or {}).get(key)
                    for key in ("claim_key", "fence_token", "attempt_id", "process_identity")
                } if committed else None,
                "worker_handoff": {
                    "claim_key": (attached.evidence_references or {}).get("claim_key"),
                    "fence_token": (attached.evidence_references or {}).get("fence_token"),
                    "attempt_id": (attached.evidence_references or {}).get("attempt_id"),
                    "worker_identity": (attached.evidence_references or {}).get("worker_identity"),
                    "state": "observed" if attached else None,
                } if attached else None,
                "recovery_block": {
                    key: blocked_refs.get(key)
                    for key in ("reason", "process_state", "claim_key", "fence_token")
                } if blocked else None,
                "invocations": log_path.read_text(encoding="utf-8").splitlines()[-40:] if log_path.exists() else [],
            }
    return evidence


def main() -> None:
    if os.environ.get("MINIME_ISSUE_817_REAL_GITHUB") != "1":
        raise SystemExit("set MINIME_ISSUE_817_REAL_GITHUB=1 to authorize real GitHub mutations")

    db = DatabaseSessionManager(_env("MINIME_TEST_DATABASE_URL"))
    _assert_database_target_817(db)
    nonce = uuid4().hex
    project_ids = (f"issue817-real-a-{nonce}", f"issue817-real-b-{nonce}")
    repos = (_env("MINIME_ISSUE_815_REPO_A"), _env("MINIME_ISSUE_815_REPO_B"))
    issue_numbers = (int(_env("MINIME_ISSUE_817_REAL_ISSUE_A")), int(_env("MINIME_ISSUE_817_REAL_ISSUE_B")))
    explore_only = os.environ.get("MINIME_ISSUE_817_REAL_EXPLORE_ONLY") == "1"
    if explore_only:
        repos = (repos[0],)
        issue_numbers = (issue_numbers[0],)
        project_ids = (project_ids[0],)
    fixture_root = Path(tempfile.mkdtemp(prefix=f"mini-me-issue817-real-{nonce}-"))
    roots = {project_ids[0]: fixture_root / "repo-private-a"}
    if not explore_only:
        roots[project_ids[1]] = fixture_root / "repo-private-b"
    runtime_root = Path(f"/tmp/mini-me-issue817-real-{nonce}")
    runtime_root.mkdir(mode=0o700, exist_ok=True)
    os.environ["MINIME_RUNTIME_ROOT"] = str(runtime_root)
    merge_gate = {"hold": True, "a_pr2_attempts": 0}
    original_merge = GitHubAdapter.merge_pull_request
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
            issue_numbers=issue_numbers,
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
        def controlled_merge(self, repository, pr_number, *args, **kwargs):
            if repository == repos[0] and merge_gate["hold"]:
                details = self.get_pull_request_details(repository, pr_number)
                data = details.data if (
                    isinstance(details, ExternalActionResult)
                    and details.outcome is ExternalOutcome.SUCCESS
                ) else None
                if isinstance(data, dict) and str(data.get("head_branch") or "").startswith("doc-close-"):
                    merge_gate["a_pr2_attempts"] += 1
                    return ExternalActionResult(
                        outcome=ExternalOutcome.FAILURE,
                        source_adapter="issue817-test-merge-gate",
                        reason_code=ExternalReasonCode.CONFLICT,
                        retry_safety=RetrySafety.SAFE,
                        error_message="controlled A PR2 gate",
                    )
            return original_merge(self, repository, pr_number, *args, **kwargs)

        GitHubAdapter.merge_pull_request = controlled_merge
        app_module.github_adapter_registry.start()

        if explore_only:
            cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=120)
            evidence = _run_evidence(db, project_ids, runtime_root)
            print("ISSUE_817_EXPLORE_EVIDENCE", json.dumps(evidence, sort_keys=True))
            run_evidence = next(iter(evidence.values()))
            assert run_evidence.get("stage") not in {"ADMITTED", "PREPARING_EXECUTION"}
            assert run_evidence.get("last_event") or run_evidence.get("invocations")
            return

        observer_error: list[BaseException] = []
        observed: dict[str, object] = {"a_pr2": None, "b_closed": False}

        def observe_and_release_a() -> None:
            try:
                deadline = time.time() + 300
                while time.time() < deadline:
                    with db.session() as session:
                        a_run = session.scalars(
                            select(OrchestrationRunModel).where(
                                OrchestrationRunModel.project_id == project_ids[0]
                            )
                        ).first()
                        if a_run and a_run.stop_details.get("pr2_number"):
                            observed["a_pr2"] = int(a_run.stop_details["pr2_number"])
                    b_issue = json.loads(_gh(repos[1], "issues", str(issue_numbers[1])))
                    observed["b_closed"] = b_issue.get("state") == "closed"
                    if observed["a_pr2"] and observed["b_closed"]:
                        a_state = json.loads(
                            _gh(repos[0], "pulls", str(observed["a_pr2"]))
                        )
                        assert a_state.get("state") == "open", "A PR2 did not remain pending"
                        assert merge_gate["a_pr2_attempts"] > 0, "A PR2 was not held by the test gate"
                        merge_gate["hold"] = False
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
        assert merge_gate["a_pr2_attempts"] > 0
        with db.session() as session:
            runs = session.scalars(
                select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))
            ).all()
            assert len(runs) == 2
            assert all(str(run.current_stage) == "COMPLETED" and not run.is_active for run in runs)
            for run in runs:
                assert run.stop_details.get("pr1_number")
                assert run.stop_details.get("pr2_number")
                repo = repos[0] if run.project_id == project_ids[0] else repos[1]
                pr1 = json.loads(_gh(repo, "pulls", str(run.stop_details["pr1_number"])))
                pr2 = json.loads(_gh(repo, "pulls", str(run.stop_details["pr2_number"])))
                issue = json.loads(_gh(repo, "issues", str(issue_numbers[0] if repo == repos[0] else issue_numbers[1])))
                assert pr1.get("merged_at"), f"PR1 was not merged for {repo}"
                assert pr2.get("merged_at"), f"PR2 was not merged for {repo}"
                assert issue.get("state") == "closed", f"issue was not closed for {repo}"
            evidence = {}
            for run in runs:
                repo = repos[0] if run.project_id == project_ids[0] else repos[1]
                explore_log = runtime_root / f".minime-issue817-invocations-{nonce}-{'repo-private-a' if run.project_id == project_ids[0] else 'repo-private-b'}.log"
                assert run.stop_details.get("explore_checkpoint"), f"Explore evidence missing for {repo}"
                assert explore_log.exists(), f"Explore invocation log missing for {repo}"
                evidence[run.project_id] = {
                    "run": run.id,
                    "pr1": run.stop_details["pr1_number"],
                    "pr2": run.stop_details["pr2_number"],
                    "issue": issue_numbers[0] if run.project_id == project_ids[0] else issue_numbers[1],
                    "pr1_url": json.loads(_gh(repo, "pulls", str(run.stop_details["pr1_number"])))['html_url'],
                    "pr2_url": json.loads(_gh(repo, "pulls", str(run.stop_details["pr2_number"])))['html_url'],
                    "explore_checkpoint": run.stop_details["explore_checkpoint"],
                    "last_event": session.scalars(
                        select(OrchestrationStageEventModel)
                        .where(OrchestrationStageEventModel.run_id == run.id)
                        .order_by(OrchestrationStageEventModel.created_at.desc())
                    ).first().event_type,
                    "invocations": explore_log.read_text(encoding="utf-8").splitlines(),
                }
            print("ISSUE_817_REAL_EVIDENCE", json.dumps(evidence, sort_keys=True))
        before_resweep = {
            repo: json.loads(_gh(repo, "issues", str(issue_number))) | {
                "pulls": json.loads(subprocess.run(
                    ["gh", "pr", "list", "-R", repo, "--state", "all", "--json", "number,title,state,mergedAt,headRefName"],
                    check=True, capture_output=True, text=True,
                ).stdout)
            }
            for repo, issue_number in zip(repos, issue_numbers, strict=True)
        }
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        after_resweep = {
            repo: json.loads(_gh(repo, "issues", str(issue_number))) | {
                "pulls": json.loads(subprocess.run(
                    ["gh", "pr", "list", "-R", repo, "--state", "all", "--json", "number,title,state,mergedAt,headRefName"],
                    check=True, capture_output=True, text=True,
                ).stdout)
            }
            for repo, issue_number in zip(repos, issue_numbers, strict=True)
        }
        assert before_resweep == after_resweep, "post-closure sweep created a duplicate external effect"
    finally:
        try:
            print("ISSUE_817_REAL_FAILURE_EVIDENCE", json.dumps(_run_evidence(db, project_ids, runtime_root), sort_keys=True))
        except Exception as evidence_error:
            print("ISSUE_817_REAL_FAILURE_EVIDENCE", json.dumps({"evidence_error": type(evidence_error).__name__}))
        GitHubAdapter.merge_pull_request = original_merge
        app_module.github_adapter_registry.close_all()
        with db.session() as session:
            from sqlalchemy import text

            bind = ", ".join(f":p{i}" for i in range(len(project_ids)))
            params = {f"p{i}": value for i, value in enumerate(project_ids)}
            session.execute(text(f"delete from orchestration_stage_events where run_id in (select id from orchestration_runs where project_id in ({bind}))"), params)
            session.execute(text("delete from recovery_claims where claim_key like any(:keys)"), {"keys": [f"dispatch:{project_id}:%" for project_id in project_ids] + [f"project:{project_id}:%" for project_id in project_ids]})
            session.execute(text(f"delete from orchestration_runs where project_id in ({bind})"), params)
            session.execute(text(f"delete from project_managed_repository_bindings where project_id in ({bind})"), params)
            session.execute(text(f"delete from projects where id in ({bind})"), params)
            session.commit()
        shutil.rmtree(fixture_root, ignore_errors=True)
        shutil.rmtree(runtime_root, ignore_errors=True)


if __name__ == "__main__":
    main()
