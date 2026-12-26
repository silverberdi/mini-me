"""Private real-scheduler proof for Issue 815 Apply/Verify isolation.

The fixture must provide two private repositories whose oldest eligible issues
already have valid, strictly validated OpenSpec proposals.  The test enters
through the real scheduler; only the external CLI is controlled locally.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete, make_url, or_, select, text

from minime.api import app as app_module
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
from minime.domain.enums import (
    ExternalOutcome,
    ExternalReasonCode,
    ProviderHealthStatus,
    ProviderResultClass,
    RetrySafety,
)
from minime.domain.models import (
    ExternalActionResult,
    Project,
    ProjectManagedRepositoryBinding,
    ProviderHealth,
    utc_now,
)
from minime.services.agent_confinement import AgentProcessConfinement
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher

_REQUIRED_ENV = (
    "MINIME_TEST_DATABASE_URL",
    "MINIME_ISSUE_815_DATABASE_NAME",
    "MINIME_ISSUE_815_REPO_A",
    "MINIME_ISSUE_815_REPO_B",
    "MINIME_ISSUE_815_WORKTREE_A",
    "MINIME_ISSUE_815_WORKTREE_B",
    "MINIME_ISSUE_815_EXPECTED_ISSUE_A",
    "MINIME_ISSUE_815_EXPECTED_ISSUE_B",
)


class _LocalIssueAdapter:
    def __init__(self, issue: dict[str, object]) -> None:
        self.issue = issue
        self.comments: list[dict[str, object]] = []

    def list_issues(self, repository: str, state: str = "open", limit: int | None = None):
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-815-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=[self.issue],
        )

    def get_issue(self, repository: str, issue_number: int):
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-815-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=self.issue,
        )

    def list_issue_comments(self, repository: str, issue_number: int):
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-815-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=list(self.comments),
        )

    def comment_issue(self, repository: str, issue_number: int, body: str, *args, **kwargs):
        comment = {"number": issue_number, "body": body}
        self.comments.append(comment)
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-815-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=comment,
        )

    def update_issue_body(self, repository: str, issue_number: int, body: str, expected_body: str | None = None):
        if expected_body is not None and self.issue.get("body") != expected_body:
            return ExternalActionResult(
                outcome=ExternalOutcome.CONFLICT,
                source_adapter="private-issue-815-fixture",
                reason_code=ExternalReasonCode.CONFLICT,
                retry_safety=RetrySafety.REQUIRES_REVIEW,
                data=None,
            )
        self.issue["body"] = body
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-815-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=self.issue,
        )

    def _git_auth_bundle(self, remote_url: str):
        return SimpleNamespace(args=(), secrets=(), env={})


class _AdapterLease:
    def __init__(self, adapter: _LocalIssueAdapter) -> None:
        self.adapter = adapter

    def __enter__(self):
        return self.adapter

    def __exit__(self, *_args):
        return False
pytestmark = pytest.mark.skipif(
    not all(os.environ.get(name) for name in _REQUIRED_ENV),
    reason="Issue 815 private scheduler fixture environment is required",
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


def _profiles(account: str) -> dict[str, dict[str, object]]:
    return {
        role: {
            "agent_id": "codex",
            "provider_id": "codex",
            "harness_id": "codex",
            "model_id": "issue-815-controlled-executor",
            "effort": "minimal",
            "account_fingerprint": account,
            "capabilities": {
                "thinking": True,
                "workflow": True,
                "file_edit": True,
                "native_operations": ["apply", "verify"],
            },
            "workflows": ["$openspec-explore", "$openspec-propose", "$openspec-apply-change", "$openspec-verify-change"],
            "skills": ["openspec-explore", "openspec-propose", "openspec-apply-change", "openspec-verify-change"],
        }
        for role in ("thinking", "execution", "independent_review", "fallback")
    }


def _executor_config(code: str) -> AppConfig:
    invocation = {
        "implementer": CliInvocationConfig(args=["-c", code, "{prompt}"], prompt_transport="argument"),
        "reviewer": CliInvocationConfig(args=["-c", code, "{prompt}"], prompt_transport="argument"),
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


def _controlled_executor(*, nonce: str, block_a: bool, fail_b_verify: bool, source_change: Path, log_root: Path) -> str:
    return f"""\
root="$PWD"
nonce={shlex.quote(nonce)}
source={shlex.quote(str(source_change))}
log={shlex.quote(str(log_root))}/.minime-issue815-invocations-$nonce-$(basename "$root").log
marker="$root/.minime-issue815-candidate-$nonce"
release={shlex.quote(str(log_root))}/.minime-issue815-release-$nonce-a
case "$0" in
  *"Assess this Request's implementation complexity"*)
    printf '%s\\n' '{{"complexity":"low","evidence":"bounded private E2E fixture"}}'
    ;;
  *"minime-request-normalizer"*)
    printf '%s\\n' '{{"normalized_body":"Feature: isolated Apply and Verify\\n\\nScenario: native workflow\\nGiven two authorized private projects\\nWhen the scheduler dispatches Apply and Verify\\nThen each project keeps its own candidate","criteria":["Each project owns its candidate and verification"],"semantic_message":"Private fixture normalization"}}'
    ;;
  *"official OpenSpec Explore"*)
    printf 'explore %s %s\\n' "$root" 'issue815-effective-account' >> "$log"
    printf '%s\\n' 'READY_TO_PROPOSE'
    ;;
  *"official OpenSpec Propose"*)
    printf 'propose %s %s\\n' "$root" 'issue815-effective-account' >> "$log"
    change=$(printf '%s' "$0" | sed -n "s/.*change '\\([^']*\\)'.*/\\1/p")
    mkdir -p "openspec/changes/$change"
    cp -R "$source/." "openspec/changes/$change/"
    printf '%s\\n' 'PROPOSE_COMPLETE'
    ;;
  *"official OpenSpec Apply"*)
    printf 'apply %s %s\\n' "$root" 'issue815-effective-account' >> "$log"
    printf '%s\\n' 'issue815-effective-account' > "$marker"
    git add "$marker"
    git -c user.name=issue815 -c user.email=issue815@example.invalid commit -m "test: issue 815 candidate" >/dev/null
    case "$root" in
      *"request-12-issue-814-private-a"*)
        if [ "{1 if block_a else 0}" = "1" ]; then
          deadline=$(( $(date +%s) + 300 ))
          while [ ! -f "$release" ] && [ "$(date +%s)" -lt "$deadline" ]; do sleep 0.05; done
          [ -f "$release" ] || exit 41
        fi
        ;;
    esac
    printf '%s\\n' 'COMPLETE'
    ;;
  *"official OpenSpec Verify"*)
    printf 'verify %s %s\\n' "$root" 'issue815-effective-account' >> "$log"
    if [ "{1 if fail_b_verify else 0}" = "1" ] && printf '%s' "$root" | grep -q "$MINIME_ISSUE_815_B_WORKTREE_TOKEN"; then
      printf 'verify-failed %s %s\\n' "$root" 'issue815-effective-account' >> "$log"
      printf '%s\\n' 'controlled B Verify failure' >&2
      exit 42
    fi
    printf '%s\\n' '{{"verdict":"READY_TO_MERGE","summary":"native Verify completed","findings":[]}}'
    ;;
  *)
    printf '%s\\n' 'unrecognized controlled Mini me prompt' >&2
    exit 64
    ;;
esac
""".replace("MINIME_ISS815_EFFECTIVE_ACCOUNT", "MINIME_ISSUE_815_EFFECTIVE_ACCOUNT")


def _stage_events(session, run_ids: list[str]) -> list[OrchestrationStageEventModel]:
    return session.scalars(
        select(OrchestrationStageEventModel)
        .where(OrchestrationStageEventModel.run_id.in_(run_ids))
        .order_by(OrchestrationStageEventModel.created_at)
    ).all()


def _assert_database_target(manager: DatabaseSessionManager) -> None:
    expected = os.environ["MINIME_ISSUE_815_DATABASE_NAME"]
    parsed = make_url(os.environ["MINIME_TEST_DATABASE_URL"])
    assert parsed.host in {"127.0.0.1", "localhost"}
    assert expected not in {"minime", "minime_test"}
    assert expected.startswith("minime_815_")
    assert parsed.database == expected
    with manager.session() as session:
        assert session.execute(text("select current_database()")).scalar_one() == expected


def _prepare_projects(manager: DatabaseSessionManager, project_ids: tuple[str, ...], roots: dict[str, Path]) -> None:
    repositories = {project_ids[0]: os.environ["MINIME_ISSUE_815_REPO_A"]}
    if len(project_ids) == 2:
        repositories[project_ids[1]] = os.environ["MINIME_ISSUE_815_REPO_B"]
    with manager.session() as session:
        uow = PostgresPersistenceUnitOfWork(session)
        uow.provider_health.save(
            ProviderHealth(
                provider="codex",
                status=ProviderHealthStatus.AVAILABLE,
                last_result_class=ProviderResultClass.SUCCESS,
                last_success_at=utc_now(),
            )
        )
        for project_id in project_ids:
            repository = repositories[project_id]
            (roots[project_id] / ".minime-managed-project.json").write_text(
                json.dumps(
                    {
                        "project_id": project_id,
                        "canonical_repository_identity": repository,
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name=project_id,
                    repository=repository,
                    provider_connections=_github_connections(repository),
                    agent_profiles=_profiles("issue815-effective-account"),
                    checks=[{"name": "issue815-noop", "command": "true"}],
                    base_branch=os.environ.get(
                        "MINIME_ISSUE_815_BASE_BRANCH_A"
                        if project_id == project_ids[0]
                        else "MINIME_ISSUE_815_BASE_BRANCH_B",
                        "main",
                    ),
                    execution_policy={"is_executor": True},
                )
            )
            uow.project_managed_repository_bindings.save(
                ProjectManagedRepositoryBinding(
                    project_id=project_id,
                    canonical_repository_identity=repositories[project_id],
                    managed_repository_root=str(roots[project_id]),
                    worktree_parent_dir=str(roots[project_id] / ".minime-worktrees"),
                )
            )
        session.commit()


def _configure_private_fetch_refs(
    monkeypatch: pytest.MonkeyPatch,
    roots: dict[str, Path],
) -> None:
    for root in roots.values():
        subprocess.run(
            ["git", "-C", str(root), "update-ref", "refs/remotes/origin/main", "HEAD"],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(root), "update-ref", "refs/heads/main", "HEAD"],
            check=True,
        )
    support_dir = Path(__file__).parent / "support"
    monkeypatch.setenv("PATH", f"{support_dir}:{os.environ['PATH']}")


def _cleanup(manager: DatabaseSessionManager, project_ids: tuple[str, ...], roots: dict[str, Path], nonce: str) -> None:
    for root in roots.values():
        for worktree in (root / ".minime-worktrees").glob("*"):
            if worktree.name not in {
                "request-12-issue-814-private-a",
                "request-12-issue-814-private-b",
            }:
                continue
            if not (worktree / f".minime-issue815-candidate-{nonce}").exists():
                continue
            for marker in worktree.glob(f".minime-issue815-*-{nonce}*"):
                marker.unlink(missing_ok=True)
            subprocess.run(
                ["git", "-C", str(root), "worktree", "remove", "--force", str(worktree)],
                check=False,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                ["git", "-C", str(root), "branch", "-D", worktree.name],
                check=False,
                capture_output=True,
                text=True,
            )
    with manager.session() as session:
        run_ids = session.scalars(
            select(OrchestrationRunModel.id).where(OrchestrationRunModel.project_id.in_(project_ids))
        ).all()
        session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(run_ids)))
        session.execute(
            delete(RecoveryClaimModel).where(
                or_(
                    RecoveryClaimModel.claim_key.in_([DurableSequentialDispatcher.project_claim_key(pid) for pid in project_ids]),
                    *[RecoveryClaimModel.claim_key.like(f"dispatch:{pid}:%") for pid in project_ids],
                )
            )
        )
        session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectManagedRepositoryBindingModel).where(ProjectManagedRepositoryBindingModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))
        session.commit()


@pytest.mark.parametrize("fail_b_verify", [False, True], ids=["b-completes-verify", "b-verify-fails"])
def test_real_scheduler_apply_verify_isolated_between_projects(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fail_b_verify: bool,
):
    database_url = os.environ["MINIME_TEST_DATABASE_URL"]
    manager = DatabaseSessionManager(database_url)
    _assert_database_target(manager)
    nonce = uuid4().hex
    project_ids = (f"issue815-a-{nonce}", f"issue815-b-{nonce}")
    roots = {}
    for project_id, source_name, repository in zip(
        project_ids,
        ("MINIME_ISSUE_815_WORKTREE_A", "MINIME_ISSUE_815_WORKTREE_B"),
        (os.environ["MINIME_ISSUE_815_REPO_A"], os.environ["MINIME_ISSUE_815_REPO_B"]),
        strict=True,
    ):
        destination = tmp_path / ("repo-a" if project_id == project_ids[0] else "repo-b")
        subprocess.run(
            ["git", "clone", "--no-local", os.environ[source_name], str(destination)],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "-C", str(destination), "remote", "set-url", "origin", f"https://github.com/{repository}.git"],
            check=True,
        )
        roots[project_id] = destination
    runtime_root = Path(f"/tmp/mini-me-issue815-{nonce}")
    runtime_root.mkdir(mode=0o700, exist_ok=True)
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv("MINIME_DATABASE_URL", database_url)
    monkeypatch.setenv("MINIME_ISSUE_815_EFFECTIVE_ACCOUNT", "issue815-effective-account")
    monkeypatch.setenv("MINIME_ISSUE_815_A_WORKTREE_TOKEN", "request-12-issue-814-private-a")
    monkeypatch.setenv("MINIME_ISSUE_815_B_WORKTREE_TOKEN", "request-12-issue-814-private-b")
    monkeypatch.setattr(AgentProcessConfinement, "codex_auth_source", staticmethod(lambda _env=None: None))
    code = _controlled_executor(
        nonce=nonce,
        block_a=True,
        fail_b_verify=fail_b_verify,
        source_change=Path(__file__).parents[1] / "openspec/changes/issue-815-apply-verify-isolation",
        log_root=runtime_root,
    )
    config = _executor_config(code)
    import minime.services.agent_runner as agent_runner_module

    monkeypatch.setattr(agent_runner_module, "load_config", lambda: config)
    original_runner = agent_runner_module.CliAgentRunner.for_project_profiles

    def configured_runner(cls, project_profiles, *, config=None, capacity_service=None, **_kwargs):
        return original_runner(project_profiles, config=config or config_value, capacity_service=None)

    config_value = config
    monkeypatch.setattr(agent_runner_module.CliAgentRunner, "for_project_profiles", classmethod(configured_runner))
    _configure_private_fetch_refs(monkeypatch, roots)
    _prepare_projects(manager, project_ids, roots)
    adapters = {
        project_ids[0]: _LocalIssueAdapter({
            "number": 12,
            "title": "Issue 814 private A",
            "body": "Feature: private Apply and Verify A\n\nScenario: isolated native stages\nGiven an authorized project\nWhen the scheduler dispatches Apply and Verify\nThen the run keeps its own worktree",
            "labels": [],
            "state": "open",
            "created_at": "2026-12-25T00:00:00Z",
            "updated_at": "2026-12-25T00:00:00Z",
            "html_url": "https://github.com/silverberdi/mini-me-r01-e2e-20261016/issues/12",
        }),
        project_ids[1]: _LocalIssueAdapter({
            "number": 12,
            "title": "Issue 814 private B",
            "body": "Feature: private Apply and Verify B\n\nScenario: isolated native stages\nGiven an authorized project\nWhen the scheduler dispatches Apply and Verify\nThen the run keeps its own worktree",
            "labels": [],
            "state": "open",
            "created_at": "2026-12-25T00:00:00Z",
            "updated_at": "2026-12-25T00:00:00Z",
            "html_url": "https://github.com/silverberdi/mini-me-f2-e2e-20261023/issues/12",
        }),
    }

    def acquire(_registry, project, _responsibility):
        return _AdapterLease(adapters[project.project_id])

    monkeypatch.setattr("minime.services.github_adapter_registry.GitHubAdapterRegistry.acquire", acquire)
    class _PassiveWakeup:
        def __init__(self, _database_url: str) -> None:
            pass

        def start(self) -> None:
            pass

        def wait(self, timeout: float) -> bool:
            time.sleep(timeout)
            return False

        def wake(self) -> None:
            pass

        def stop(self) -> None:
            pass

    monkeypatch.setattr("minime.services.scheduler_wakeup.SchedulerWakeupBridge", _PassiveWakeup)
    app_module.github_adapter_registry.start()
    release_a: Path | None = None
    monitor_error: list[BaseException] = []
    b_verified = threading.Event()
    observed: list[object] = []
    a_snapshot_before_b_terminal: tuple[str, str | None, str, str] | None = None
    a_snapshot_after_b_terminal: tuple[str, str | None, str, str] | None = None

    def observe_scheduler_progress() -> None:
        nonlocal a_snapshot_before_b_terminal, a_snapshot_after_b_terminal, release_a
        try:
            deadline = time.time() + 600
            while time.time() < deadline:
                with manager.session() as session:
                    runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
                    if runs:
                        observed[:] = [(run.project_id, run.current_stage, run.stop_outcome, run.human_gate) for run in runs]
                    if len(runs) != 2:
                        time.sleep(0.1)
                        continue
                    by_project = {run.project_id: run for run in runs}
                    events = _stage_events(session, [run.id for run in runs])
                    a_events = [event for event in events if event.run_id == by_project[project_ids[0]].id]
                    b_events = [event for event in events if event.run_id == by_project[project_ids[1]].id]
                    a_apply_started = any(event.event_type == "STAGE_INVOCATION_PROCESS_STARTED" and event.from_stage == "IMPLEMENTING" for event in a_events)
                    b_verify_terminal = next(
                        (
                            event
                            for event in b_events
                            if event.event_type in {"STAGE_INVOCATION_COMPLETED", "STAGE_INVOCATION_FAILED"}
                            and event.from_stage == "VERIFYING"
                        ),
                        None,
                    )
                    if fail_b_verify and b_verify_terminal is None:
                        b_verify_terminal = next(
                            (
                                event
                                for path in runtime_root.glob(f".minime-issue815-invocations-{nonce}-*.log")
                                if "verify-failed" in path.read_text()
                                for event in b_events
                                if event.event_type == "STAGE_INVOCATION_PROCESS_STARTED"
                                and event.from_stage == "VERIFYING"
                            ),
                            None,
                        )
                    if a_apply_started and a_snapshot_before_b_terminal is None:
                        a_starts = [
                            event for event in a_events
                            if event.event_type == "STAGE_INVOCATION_STARTED"
                            and event.from_stage == "IMPLEMENTING"
                        ]
                        assert len(a_starts) == 1
                        a_candidate = a_starts[0].evidence_references["candidate"]
                        a_snapshot_before_b_terminal = (
                            str(by_project[project_ids[0]].current_stage),
                            by_project[project_ids[0]].current_candidate_sha,
                            a_candidate["run_id"],
                            a_candidate.get("candidate_sha") or a_candidate.get("sha"),
                        )
                        release_a = runtime_root / f".minime-issue815-release-{nonce}-a"
                    if b_verify_terminal is not None and not b_verified.is_set():
                        assert release_a is not None
                        a_apply_start = next(
                            event
                            for event in a_events
                            if event.event_type == "STAGE_INVOCATION_STARTED"
                            and event.from_stage == "IMPLEMENTING"
                        )
                        a_candidate = a_apply_start.evidence_references["candidate"]
                        a_snapshot_after_b_terminal = (
                            str(by_project[project_ids[0]].current_stage),
                            by_project[project_ids[0]].current_candidate_sha,
                            a_candidate["run_id"],
                            a_candidate.get("candidate_sha") or a_candidate.get("sha"),
                        )
                        release_a.touch()
                        b_verified.set()
                    if b_verified.is_set():
                        a_verify_completed = any(
                            event.event_type == "STAGE_INVOCATION_COMPLETED"
                            and event.from_stage == "VERIFYING"
                            for event in a_events
                        )
                        if a_verify_completed:
                            return
                time.sleep(0.1)
            raise AssertionError("B did not complete native Verify while A was blocked in Apply")
        except BaseException as exc:
            monitor_error.append(exc)

    monitor = threading.Thread(target=observe_scheduler_progress, daemon=True)
    try:
        monitor.start()
        cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=600)
        monitor.join(timeout=5)
        if not b_verified.is_set():
            with manager.session() as session:
                runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
                snapshot = [(run.project_id, run.current_stage, run.stop_outcome, run.human_gate) for run in runs]
                event_snapshot = [
                        (event.run_id, event.from_stage, event.event_type, event.evidence_references)
                    for event in _stage_events(session, [run.id for run in runs])
                ]
            raise AssertionError(f"B did not complete native Verify while A was blocked in Apply; monitor={monitor_error!r}; observed={observed!r}; runs={snapshot!r}; events={event_snapshot!r}")
        assert not monitor_error, monitor_error
        with manager.session() as session:
            runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
            assert len(runs) == 2
            by_project = {run.project_id: run for run in runs}
            events = _stage_events(session, [run.id for run in runs])
            a_run = by_project[project_ids[0]]
            a_apply_events = [
                event for event in events
                if event.run_id == a_run.id
                and event.event_type == "STAGE_INVOCATION_STARTED"
                and event.from_stage == "IMPLEMENTING"
            ]
            assert len(a_apply_events) == 1
            a_apply_candidate_sha = (
                a_apply_events[0].evidence_references["candidate"].get("candidate_sha")
                or a_apply_events[0].evidence_references["candidate"].get("sha")
            )
            for project_id in project_ids:
                run = by_project[project_id]
                stage_events = [event for event in events if event.run_id == run.id]
                apply = [event for event in stage_events if event.event_type == "STAGE_INVOCATION_STARTED" and event.from_stage == "IMPLEMENTING"]
                verify = [event for event in stage_events if event.event_type == "STAGE_INVOCATION_STARTED" and event.from_stage == "VERIFYING"]
                assert len(apply) == 1 and len(verify) == 1
                apply_candidate = apply[0].evidence_references["candidate"]
                verify_candidate = verify[0].evidence_references["candidate"]
                assert apply_candidate["worktree"] == verify_candidate["worktree"]
                assert apply_candidate["worktree"].startswith(str(roots[project_id]))
                assert apply[0].evidence_references["candidate"]["run_id"] == run.id
                assert verify[0].evidence_references["candidate"]["run_id"] == run.id
                for stage, starts in (("IMPLEMENTING", apply), ("VERIFYING", verify)):
                    attempt_ids = [event.evidence_references["attempt_id"] for event in starts]
                    assert len(attempt_ids) == len(set(attempt_ids))
                    terminals = [
                        event for event in stage_events
                        if event.event_type in {"STAGE_INVOCATION_COMPLETED", "STAGE_INVOCATION_FAILED"}
                        and event.from_stage == stage
                    ]
                    assert {event.evidence_references["attempt_id"] for event in terminals} == set(attempt_ids)
                for event in (apply[0], verify[0]):
                    assert event.evidence_references["execution_role"] == "execution"
                    assert event.evidence_references["provider_id"] == "codex"
                    assert event.evidence_references["model_id"] == "issue-815-controlled-executor"
                assert apply[0].evidence_references["provider_id"] == verify[0].evidence_references["provider_id"]
                assert apply[0].evidence_references["model_id"] == verify[0].evidence_references["model_id"]
            assert len({
                event.evidence_references["candidate"]["worktree"]
                for run in by_project.values()
                for event in events
                if event.run_id == run.id
                and event.event_type == "STAGE_INVOCATION_STARTED"
                and event.from_stage == "IMPLEMENTING"
            }) == 2
            assert by_project[project_ids[0]].id != by_project[project_ids[1]].id
            if fail_b_verify:
                assert any(event.event_type == "STAGE_INVOCATION_FAILED" and event.from_stage == "VERIFYING" for event in events if event.run_id == by_project[project_ids[1]].id)
                assert a_snapshot_before_b_terminal is not None
                assert a_snapshot_after_b_terminal == a_snapshot_before_b_terminal
                assert a_snapshot_before_b_terminal[0].endswith("IMPLEMENTING")
                assert a_snapshot_before_b_terminal[2] == by_project[project_ids[0]].id
                assert a_snapshot_before_b_terminal[3] == a_apply_candidate_sha
            else:
                assert any(event.event_type == "STAGE_INVOCATION_COMPLETED" and event.from_stage == "VERIFYING" for event in events if event.run_id == by_project[project_ids[1]].id)
            assert any(event.event_type == "STAGE_INVOCATION_COMPLETED" and event.from_stage == "VERIFYING" for event in events if event.run_id == by_project[project_ids[0]].id)
            print(f"ISSUE_815_EVIDENCE A_RUN={by_project[project_ids[0]].id} B_RUN={by_project[project_ids[1]].id} B_VERIFY={'FAIL' if fail_b_verify else 'PASS'} A_RELEASED=YES")
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        with manager.session() as session:
            repeated_runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
            repeated_events = _stage_events(session, [run.id for run in repeated_runs])
            for run in repeated_runs:
                assert sum(event.event_type == "STAGE_INVOCATION_STARTED" and event.from_stage == "IMPLEMENTING" for event in repeated_events if event.run_id == run.id) == 1
                assert sum(event.event_type == "STAGE_INVOCATION_STARTED" and event.from_stage == "VERIFYING" for event in repeated_events if event.run_id == run.id) == 1
    finally:
        if release_a is not None:
            release_a.touch()
        _cleanup(manager, project_ids, roots, nonce)
        app_module.github_adapter_registry.close_all()
