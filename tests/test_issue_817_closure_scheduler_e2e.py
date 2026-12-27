"""Private real-scheduler proof for Issue 817 post-merge closure isolation."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete, make_url, or_, select, text, update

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
from minime.domain.models import ExternalActionResult
from minime.services.agent_confinement import AgentProcessConfinement
from minime.services.durable_sequential_dispatch import DurableSequentialDispatcher
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.worktree_manager import WorktreeManager

from tests.test_issue_815_apply_verify_scheduler_e2e import (
    _AdapterLease,
    _cleanup,
    _configure_private_fetch_refs,
    _executor_config,
    _github_connections,
    _prepare_projects,
)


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

pytestmark = pytest.mark.skipif(
    not all(os.environ.get(name) for name in _REQUIRED_ENV),
    reason="Issue 817 private scheduler fixture environment is required",
)


def _assert_database_target_817(manager: DatabaseSessionManager) -> None:
    expected = os.environ["MINIME_ISSUE_815_DATABASE_NAME"]
    parsed = make_url(os.environ["MINIME_TEST_DATABASE_URL"])
    assert parsed.host in {"127.0.0.1", "localhost"}
    assert expected not in {"minime", "minime_test"}
    assert expected.startswith("minime_817_")
    assert parsed.database == expected
    with manager.session() as session:
        assert session.execute(text("select current_database()")).scalar_one() == expected


class _ClosureAdapter:
    def __init__(self, issue: dict[str, object], *, gate_pr2_once: bool, repository_root: Path) -> None:
        self._repo = object()
        self.issue = issue
        self.comments: list[dict[str, object]] = []
        self.prs: dict[int, dict[str, object]] = {}
        self.next_pr = 100
        self.gate_pr2_once = gate_pr2_once
        self.pr2_failures = 0
        self.effects: list[tuple[str, str, int | None]] = []
        self.repository_root = repository_root

    def list_issues(self, repository: str, state: str = "open", limit: int | None = None):
        data = [self.issue] if self.issue.get("state") == "open" else []
        return self._success(data)

    def get_issue(self, repository: str, issue_number: int):
        return self._success(self.issue)

    def list_issue_comments(self, repository: str, issue_number: int):
        return self._success(list(self.comments))

    def comment_issue(self, repository: str, issue_number: int, body: str, *args, **kwargs):
        self.comments.append({"number": issue_number, "body": body})
        return self._success(self.comments[-1])

    def create_pull_request(self, **kwargs):
        number = self.next_pr
        self.next_pr += 1
        data = {
            "number": number,
            "html_url": f"https://github.com/{kwargs['repository']}/pull/{number}",
            "state": "open",
            "head_branch": kwargs.get("branch"),
            "base_branch": kwargs.get("base", "main"),
            "head_sha": kwargs.get("head_sha"),
            "is_merged": False,
            "merged": False,
        }
        self.prs[number] = data
        self.effects.append(("pr_created", str(kwargs.get("repository")), number))
        return self._success(data)

    def get_pull_request_details(self, repository: str, pr_number: int):
        return self._success(dict(self.prs[pr_number]))

    def merge_pull_request(self, **kwargs):
        number = int(kwargs.get("pr_number") or kwargs.get("pull_number"))
        pr = self.prs[number]
        is_doc = str(pr.get("head_branch") or "").startswith("doc-close-")
        if is_doc and self.gate_pr2_once and self.pr2_failures == 0 and str(kwargs.get("repository", "")).endswith("r01-e2e-20261016"):
            self.pr2_failures += 1
            self.effects.append(("pr2_gate", str(kwargs.get("repository")), number))
            return self._failure("controlled A PR2 gate")
        if not is_doc:
            subprocess.run(
                ["git", "-C", str(self.repository_root), "merge", "--ff-only", str(pr.get("head_branch"))],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                ["git", "-C", str(self.repository_root), "update-ref", "refs/remotes/origin/main", "main"],
                check=True,
                capture_output=True,
                text=True,
            )
        merge_sha = f"merge-{number}-{pr['head_sha']}"
        pr.update({"state": "closed", "is_merged": True, "merged": True, "merge_commit_sha": merge_sha})
        self.effects.append(("pr_merged", str(kwargs.get("repository")), number))
        return self._success({"merged": True, "sha": merge_sha})

    def close_issue(self, repository: str, issue_number: int, comment: str):
        self.issue["state"] = "closed"
        self.effects.append(("issue_closed", repository, issue_number))
        return self._success({"closed": True})

    def update_issue_body(self, repository: str, issue_number: int, body: str, expected_body: str | None = None):
        self.issue["body"] = body
        return self._success(self.issue)

    def _git_auth_bundle(self, remote_url: str):
        return SimpleNamespace(args=(), secrets=(), env={})

    @staticmethod
    def _success(data):
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-817-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=data,
        )

    @staticmethod
    def _failure(message: str):
        return ExternalActionResult(
            outcome=ExternalOutcome.FAILURE,
            source_adapter="private-issue-817-fixture",
            reason_code=ExternalReasonCode.CONFLICT,
            retry_safety=RetrySafety.SAFE,
            error_message=message,
        )


def _controlled_executor(*, nonce: str, source_change: Path, log_root: Path, issue_numbers: tuple[int, ...] = (12, 12)) -> str:
    return f"""\
root="$PWD"
nonce={shlex.quote(nonce)}
source={shlex.quote(str(source_change))}
issue_a={issue_numbers[0]}
issue_b={issue_numbers[1] if len(issue_numbers) > 1 else issue_numbers[0]}
case "$root" in *private-b*) fixture_id=repo-private-b ;; *) fixture_id=repo-private-a ;; esac
log={shlex.quote(str(log_root))}/.minime-issue817-invocations-$nonce-$fixture_id.log
case "$0" in
  *"Assess this Request's implementation complexity"*)
    printf '%s\\n' '{{"complexity":"low","evidence":"private closure fixture"}}'
    ;;
  *"minime-request-normalizer"*)
    printf '%s\\n' '{{"normalized_body":"Feature: independent closure\\n\\nScenario: native closure\\nGiven two authorized projects\\nWhen the scheduler closes both runs\\nThen each project keeps its own PR1, PR2 and issue","criteria":["Each project closes independently"],"semantic_message":"Private fixture normalization"}}'
    ;;
  *"official OpenSpec Explore"*)
    printf 'explore %s\\n' "$root" >> "$log"
    printf '%s\\n' 'READY_TO_PROPOSE'
    ;;
  *"official OpenSpec Propose"*)
    change=$(printf '%s' "$0" | sed -n "s/.*change '\\([^']*\\)'.*/\\1/p")
    if [ -z "$change" ]; then case "$root" in *private-b*) change=req-$issue_b-issue-817-private-b ;; *) change=req-$issue_a-issue-817-private-a ;; esac; fi
    mkdir -p "openspec/changes/$change"
    cp -R "$source/." "openspec/changes/$change/"
    printf 'propose %s %s\\n' "$root" "$change" >> "$log"
    printf '%s\\n' 'PROPOSE_COMPLETE'
    ;;
  *"official OpenSpec Apply"*)
    marker="$root/.minime-issue817-candidate-$nonce"
    printf 'apply %s\\n' "$root" >> "$log"
    printf '%s\\n' 'issue817-effective-account' > "$marker"
    change=$(printf '%s' "$0" | sed -n "s/.*change '\([^']*\)'.*/\1/p")
    if [ -z "$change" ]; then case "$root" in *private-b*) change=req-$issue_b-issue-817-private-b ;; *) change=req-$issue_a-issue-817-private-a ;; esac; fi
    git add "$marker"
    git add "openspec/changes/$change"
    git -c user.name=issue817 -c user.email=issue817@example.invalid commit -m 'test: issue 817 candidate' >/dev/null
    printf '%s\\n' 'COMPLETE'
    ;;
  *"official OpenSpec Verify"*)
    printf 'verify %s\\n' "$root" >> "$log"
    printf '%s\\n' '{{"verdict":"READY_TO_MERGE","summary":"native Verify completed","findings":[]}}'
    ;;
  *"minime-pr-preparer skill"*)
    case "$root" in *private-b*) issue="$issue_b" ;; *) issue="$issue_a" ;; esac
    printf '%s\\n' "{{\\\"title\\\":\\\"Issue 817 private closure\\\",\\\"body\\\":\\\"Addresses #$issue. Native closure evidence is recorded per project.\\\"}}"
    ;;
  *"official OpenSpec Sync"*)
    printf 'sync %s\\n' "$root" >> "$log"
    mkdir -p openspec/specs/issue-817-closure
    sed 's/^## ADDED Requirements$/## Requirements/' "$source/specs/issue-817-closure/spec.md" > openspec/specs/issue-817-closure/spec.md
    printf '\\n#### Scenario: Sync records the completed change\\n- **WHEN** the native sync workflow runs\\n- **THEN** the accepted closure capability is present in the main spec\\n' >> openspec/specs/issue-817-closure/spec.md
    openspec validate --specs --no-interactive >/dev/null
    git add openspec/specs/issue-817-closure/spec.md
    git -c user.name=issue817 -c user.email=issue817@example.invalid commit -m 'docs: sync issue 817 spec' >/dev/null
    printf '%s\\n' 'COMPLETE'
    ;;
  *"official OpenSpec Archive"*)
    change=$(printf '%s' "$0" | sed -n "s/.*change '\\([^']*\\)'.*/\\1/p")
    if [ -z "$change" ]; then case "$root" in *private-b*) change=req-$issue_b-issue-817-private-b ;; *) change=req-$issue_a-issue-817-private-a ;; esac; fi
    printf 'archive %s %s\\n' "$root" "$change" >> "$log"
    if ! archive_output=$(openspec archive --yes --skip-specs "$change" 2>&1); then
      printf '%s\n' "$archive_output" >> "$log"
      exit 42
    fi
    printf '%s\n' "$archive_output" >> "$log"
    printf '%s\\n' 'COMPLETE'
    ;;
  *)
    printf '%s\\n' 'unrecognized controlled Mini me prompt' >&2
    exit 64
    ;;
esac
"""


def _stage_events(session, run_ids: list[str]):
    return session.scalars(
        select(OrchestrationStageEventModel)
        .where(OrchestrationStageEventModel.run_id.in_(run_ids))
        .order_by(OrchestrationStageEventModel.created_at)
    ).all()


def _cleanup_closure(manager, project_ids, roots, nonce):
    _cleanup(manager, project_ids, roots, nonce)
    with manager.session() as session:
        run_ids = session.scalars(select(OrchestrationRunModel.id).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
        session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(run_ids)))
        session.execute(delete(RecoveryClaimModel).where(or_(RecoveryClaimModel.claim_key.in_([DurableSequentialDispatcher.project_claim_key(pid) for pid in project_ids]), *[RecoveryClaimModel.claim_key.like(f"dispatch:{pid}:%") for pid in project_ids])))
        session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectManagedRepositoryBindingModel).where(ProjectManagedRepositoryBindingModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))
        session.commit()


def _enable_closure_workflows(manager: DatabaseSessionManager, project_ids: tuple[str, ...]) -> None:
    with manager.session() as session:
        uow = PostgresPersistenceUnitOfWork(session)
        for project_id in project_ids:
            project = uow.projects.get_by_id(project_id)
            for profile in project.agent_profiles.values():
                profile["workflows"] = list(profile.get("workflows", [])) + [
                    "$openspec-sync-specs",
                    "$openspec-archive-change",
                ]
                profile["skills"] = list(profile.get("skills", [])) + [
                    "openspec-sync-specs",
                    "openspec-archive-change",
                ]
            uow.projects.save(project)
        session.commit()


def test_doc_closing_recovery_uses_worker_handoff_identity():
    """An expired scheduler lease must be judged by the attached worker, not the scheduler."""
    suffix = uuid4().hex
    project_id = f"issue817-handoff-{suffix}"
    run_id = f"issue817-handoff-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    scheduler_identity = {"status": "AVAILABLE", "host": "test-host", "boot_id": "boot-1", "pid": 1001}
    worker_identity = {"status": "AVAILABLE", "host": "test-host", "boot_id": "boot-1", "pid": 2002}
    try:
        with manager.session() as session:
            session.add(ProjectModel(id=project_id, display_name="Issue 817 handoff", repository="issue817-test"))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=f"issue817-{suffix}",
                base_sha="0" * 40, current_stage="DOC_CLOSING", resumable_stage="DOC_CLOSING",
                current_generation=1, is_active=True,
            ))
        with manager.session() as session:
            lease = DurableSequentialDispatcher(session).take(
                run_id=run_id, stage="DOC_CLOSING", generation=1, candidate_sha=None,
                owner_instance_id=f"issue817-scheduler-{suffix}", process_identity=scheduler_identity,
            ).lease
            assert lease is not None
            DurableSequentialDispatcher(session).attach_worker(lease, worker_identity)
            session.commit()
        with manager.session() as session:
            attached = session.scalars(select(OrchestrationStageEventModel).where(
                OrchestrationStageEventModel.run_id == run_id,
                OrchestrationStageEventModel.event_type == "DISPATCH_WORKER_ATTACHED",
            )).all()
            assert len(attached) == 1
            assert attached[0].evidence_references["worker_identity"] == worker_identity
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.in_([
                    DurableSequentialDispatcher.project_claim_key(project_id), lease.claim_key,
                ])
            ).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            blocked = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue817-recovery-{suffix}",
                process_state=lambda identity: "GONE" if identity == worker_identity else "LIVE",
            )
            assert blocked and blocked[0].status == "DISPATCH"
            assert blocked[0].reason == "owner_absent"
            DurableSequentialDispatcher(session).release(blocked[0].lease)
            session.commit()

    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id == run_id))
            session.execute(delete(RecoveryClaimModel).where(
                or_(
                    RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_id),
                    RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:{run_id}:%"),
                )
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
            session.commit()


def test_recovery_does_not_reuse_old_worker_handoff_for_new_fence():
    """A recovered lease without a new handoff remains blocked by its current owner."""
    suffix = uuid4().hex
    project_id = f"issue817-fence-{suffix}"
    run_id = f"issue817-fence-run-{suffix}"
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    old_worker = {"status": "AVAILABLE", "host": "test-host", "boot_id": "boot-1", "pid": 3003}
    try:
        with manager.session() as session:
            session.add(ProjectModel(id=project_id, display_name="Issue 817 fence", repository="issue817-test"))
            session.add(OrchestrationRunModel(
                id=run_id, project_id=project_id, change_name=f"issue817-{suffix}",
                base_sha="0" * 40, current_stage="DOC_CLOSING", resumable_stage="DOC_CLOSING",
                current_generation=1, is_active=True,
            ))
        with manager.session() as session:
            old = DurableSequentialDispatcher(session).take(
                run_id=run_id, stage="DOC_CLOSING", generation=1, candidate_sha=None,
                owner_instance_id=f"issue817-old-{suffix}",
                process_identity={"status": "AVAILABLE", "host": "test-host", "boot_id": "boot-1", "pid": 1001},
            ).lease
            assert old is not None
            DurableSequentialDispatcher(session).attach_worker(old, old_worker)
            session.commit()
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.in_([
                    DurableSequentialDispatcher.project_claim_key(project_id), old.claim_key,
                ])
            ).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            recovered = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue817-new-{suffix}",
                process_state=lambda identity: "GONE" if identity == old_worker else "LIVE",
            )
            assert recovered and recovered[0].status == "DISPATCH"
            new = recovered[0].lease
            assert new is not None and new.fence_token > old.fence_token
            session.commit()
        with manager.session() as session:
            session.execute(update(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.in_([
                    DurableSequentialDispatcher.project_claim_key(project_id), new.claim_key,
                ])
            ).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            blocked = DurableSequentialDispatcher(session).reconcile_pending(
                owner_instance_id=f"issue817-check-{suffix}",
                process_state=lambda identity: "GONE" if identity == old_worker else "LIVE",
            )
            assert blocked and blocked[0].status == "WAIT"
            assert blocked[0].reason == "owner_live"
            session.commit()
    finally:
        with manager.session() as session:
            session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id == run_id))
            session.execute(delete(RecoveryClaimModel).where(
                or_(
                    RecoveryClaimModel.claim_key == DurableSequentialDispatcher.project_claim_key(project_id),
                    RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:{run_id}:%"),
                )
            ))
            session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.id == run_id))
            session.execute(delete(ProjectModel).where(ProjectModel.id == project_id))
            session.commit()
def test_real_scheduler_closes_two_projects_independently(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    manager = DatabaseSessionManager(os.environ["MINIME_TEST_DATABASE_URL"])
    _assert_database_target_817(manager)
    nonce = uuid4().hex
    project_ids = (f"issue817-a-{nonce}", f"issue817-b-{nonce}")
    roots = {}
    for project_id, source_name, repository in zip(
        project_ids,
        ("MINIME_ISSUE_815_WORKTREE_A", "MINIME_ISSUE_815_WORKTREE_B"),
        (os.environ["MINIME_ISSUE_815_REPO_A"], os.environ["MINIME_ISSUE_815_REPO_B"]),
        strict=True,
    ):
        destination = tmp_path / ("repo-a" if project_id == project_ids[0] else "repo-b")
        subprocess.run(["git", "clone", "--no-local", os.environ[source_name], str(destination)], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(destination), "remote", "set-url", "origin", f"https://github.com/{repository}.git"], check=True)
        roots[project_id] = destination
    runtime_root = Path(f"/tmp/mini-me-issue817-{nonce}")
    runtime_root.mkdir(mode=0o700, exist_ok=True)
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv("MINIME_DATABASE_URL", os.environ["MINIME_TEST_DATABASE_URL"])
    monkeypatch.setenv("MINIME_ISSUE_815_EFFECTIVE_ACCOUNT", "issue817-effective-account")
    monkeypatch.setenv("MINIME_ISSUE_815_A_WORKTREE_TOKEN", "request-12-issue-814-private-a")
    monkeypatch.setenv("MINIME_ISSUE_815_B_WORKTREE_TOKEN", "request-12-issue-814-private-b")
    monkeypatch.setattr(AgentProcessConfinement, "codex_auth_source", staticmethod(lambda _env=None: None))
    code = _controlled_executor(nonce=nonce, source_change=Path(__file__).parents[1] / "openspec/changes/issue-817-cierre-multiproyecto", log_root=runtime_root)
    import minime.services.agent_runner as agent_runner_module
    config = _executor_config(code)
    monkeypatch.setattr(agent_runner_module, "load_config", lambda: config)
    original_runner = agent_runner_module.CliAgentRunner.for_project_profiles
    monkeypatch.setattr(agent_runner_module.CliAgentRunner, "for_project_profiles", classmethod(lambda cls, profiles, *, config=None, capacity_service=None, **kwargs: original_runner(profiles, config=config or config_value, capacity_service=None)))
    config_value = config
    _configure_private_fetch_refs(monkeypatch, roots)
    _prepare_projects(manager, project_ids, roots)
    _enable_closure_workflows(manager, project_ids)
    adapters = {
        project_ids[0]: _ClosureAdapter({"number": 12, "title": "Issue 817 private A", "body": "Feature: closure A", "labels": [], "state": "open", "created_at": "2026-12-27T00:00:00Z", "updated_at": "2026-12-27T00:00:00Z", "html_url": "https://github.com/silverberdi/mini-me-r01-e2e-20261016/issues/12"}, gate_pr2_once=False, repository_root=roots[project_ids[0]]),
        project_ids[1]: _ClosureAdapter({"number": 12, "title": "Issue 817 private B", "body": "Feature: closure B", "labels": [], "state": "open", "created_at": "2026-12-27T00:00:00Z", "updated_at": "2026-12-27T00:00:00Z", "html_url": "https://github.com/silverberdi/mini-me-f2-e2e-20261023/issues/12"}, gate_pr2_once=False, repository_root=roots[project_ids[1]]),
    }
    monkeypatch.setattr("minime.services.github_adapter_registry.GitHubAdapterRegistry.acquire", lambda _registry, project, _responsibility: _AdapterLease(adapters[project.project_id]))
    monkeypatch.setattr("minime.services.scheduler_wakeup.SchedulerWakeupBridge", type("PassiveWakeup", (), {"__init__": lambda self, _url: None, "start": lambda self: None, "wait": lambda self, timeout: time.sleep(timeout) or False, "wake": lambda self: None, "stop": lambda self: None}))
    monkeypatch.setattr(NativeOrchestrationCoordinator, "_push_branch", lambda self, path, branch: _async_noop())
    original_git = WorktreeManager._git
    async def no_remote_fetch(self, args, *args2, **kwargs):
        if tuple(args) == ("fetch", "origin", "main"):
            return ""
        return await original_git(self, args, *args2, **kwargs)
    monkeypatch.setattr(WorktreeManager, "_git", no_remote_fetch)
    original_doc_worktree = WorktreeManager.create_documentation_worktree
    async def materialize_merged_change(self, *args, **kwargs):
        info = await original_doc_worktree(self, *args, **kwargs)
        change_name = kwargs.get("change_name")
        change_target = info.path / "openspec" / "changes" / str(change_name)
        change_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            Path(__file__).parents[1] / "openspec" / "changes" / "issue-817-cierre-multiproyecto",
            change_target,
            dirs_exist_ok=True,
        )
        spec_target = info.path / "openspec" / "specs" / "issue-817-closure" / "spec.md"
        spec_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(
            Path(__file__).parents[1] / "openspec" / "changes" / "issue-817-cierre-multiproyecto" / "specs" / "issue-817-closure" / "spec.md",
            spec_target,
        )
        return info
    monkeypatch.setattr(WorktreeManager, "create_documentation_worktree", materialize_merged_change)
    app_module.github_adapter_registry.start()
    try:
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=300)
        with manager.session() as session:
            runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))).all()
            assert len(runs) == 2
            events = _stage_events(session, [run.id for run in runs])
            by_project = {run.project_id: run for run in runs}
            for project_id in project_ids:
                run = by_project[project_id]
                assert str(run.current_stage) == "COMPLETED"
                assert run.is_active is False
                run_events = [e for e in events if e.run_id == run.id]
                assert any(e.event_type == "DISPATCH_WORKER_ATTACHED" for e in run_events)
                assert sum(e.event_type == "STAGE_INVOCATION_STARTED" and e.from_stage == "DOC_CLOSING" for e in run_events) == 2
                assert any(e.event_type == "STAGE_INVOCATION_COMPLETED" and e.from_stage == "DOC_CLOSING" for e in run_events)
                assert run.stop_details.get("pr1_number") is not None
                assert run.stop_details.get("pr2_number") is not None
                assert run.stop_details.get("pr1_number") != run.stop_details.get("pr2_number")
                adapter = adapters[project_id]
                assert sum(effect[0] == "pr_created" for effect in adapter.effects) == 2
                assert sum(effect[0] == "pr_merged" for effect in adapter.effects) == 2
                assert sum(effect[0] == "issue_closed" for effect in adapter.effects) == 1
                assert adapter.prs[run.stop_details["pr1_number"]]["head_branch"] != adapter.prs[run.stop_details["pr2_number"]]["head_branch"]
            assert adapters[project_ids[1]].issue["state"] == "closed"
            assert adapters[project_ids[0]].issue["state"] == "closed"
            print("ISSUE_817_EVIDENCE", json.dumps({pid: {"run": by_project[pid].id, "pr1": by_project[pid].stop_details["pr1_number"], "pr2": by_project[pid].stop_details["pr2_number"]} for pid in project_ids}, sort_keys=True))
        before = {pid: len(adapters[pid].effects) for pid in project_ids}
        cli_main.scheduler_run_cmd(poll_interval=0, max_iterations=1)
        assert before == {pid: len(adapters[pid].effects) for pid in project_ids}
    finally:
        _cleanup_closure(manager, project_ids, roots, nonce)
        app_module.github_adapter_registry.close_all()


async def _async_noop():
    return None
