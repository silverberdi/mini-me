"""Private scheduler proof for #814: Propose stays isolated per project."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete, make_url, or_, select, text

from minime.adapters.openspec import OpenSpecAdapter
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
from minime.domain.enums import ExternalOutcome, ExternalReasonCode, RetrySafety
from minime.domain.models import ExternalActionResult, Project, ProjectManagedRepositoryBinding
from minime.services.agent_runner import CliAgentRunner

pytestmark = pytest.mark.skipif(
    not os.environ.get("MINIME_ISSUE_814_DATABASE_URL"),
    reason="an explicitly isolated #814 PostgreSQL URL is required",
)


class _LocalIssueAdapter:
    def __init__(self, issues: list[dict[str, object]]) -> None:
        self.issues = issues
        self.comments: list[dict[str, object]] = []

    def list_issues(self, repository: str, state: str = "open", limit: int | None = None):
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-814-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=self.issues,
        )

    def get_issue(self, repository: str, issue_number: int):
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-814-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=next(item for item in self.issues if item["number"] == issue_number),
        )

    def list_issue_comments(self, repository: str, issue_number: int):
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-814-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data=list(self.comments),
        )

    def comment_issue(self, repository: str, issue_number: int, body: str, *args, **kwargs):
        self.comments.append({"issue_number": issue_number, "body": body})
        return ExternalActionResult(
            outcome=ExternalOutcome.SUCCESS,
            source_adapter="private-issue-814-fixture",
            reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
            retry_safety=RetrySafety.SAFE,
            data={"number": issue_number, "body": body},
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


_EXECUTOR = r'''case "$0" in
  *"minime-request-normalizer"*)
    printf '%s\n' '{"normalized_body":"Feature: isolated propose\n\nScenario: native proposal\nGiven two authorized projects\nWhen the scheduler dispatches Propose\nThen each worktree owns its proposal","criteria":["Each project owns its change"],"semantic_message":"Private fixture normalization"}'
    ;;
  *"Execute official OpenSpec Explore"*)
    printf '%s\n' "explore-$PWD" >> "$MINIME_ISSUE_814_CONTROL/invocations"
    printf '%s\n' 'COMPLETE'
    ;;
  *"Execute official OpenSpec Propose"*)
    change=$(printf '%s' "$0" | sed -n "s/.*change '\([^']*\)'.*/\1/p")
    case "$PWD" in
      *"request-__ISSUE_814_B_NUMBER__-"*)
        while [ ! -e "$MINIME_ISSUE_814_CONTROL/allow-b-propose" ]; do sleep 0.05; done
        ;;
    esac
    mkdir -p "openspec/changes/$change"
    cp -R "$MINIME_ISSUE_814_SOURCE_CHANGE/." "openspec/changes/$change/"
    touch .issue-814-propose-invoked
    printf '%s\n' "propose-$PWD-$change" >> "$MINIME_ISSUE_814_CONTROL/invocations"
    printf '%s\n' 'COMPLETE'
    ;;
  *"Execute official OpenSpec Apply"*)
    printf '%s\n' "apply-$PWD" >> "$MINIME_ISSUE_814_CONTROL/invocations"
    printf '%s\n' 'COMPLETE'
    ;;
  *"Execute official OpenSpec Verify"*)
    printf '%s\n' "verify-$PWD" >> "$MINIME_ISSUE_814_CONTROL/invocations"
    printf '%s\n' 'COMPLETE'
    ;;
  *"Assess this Request's implementation complexity"*)
    printf '%s\n' '{"complexity":"high","evidence":"The proposal remains at independent review"}'
    ;;
  *"You are the independent reviewer agent"*)
    printf '%s\n' "review-$PWD" >> "$MINIME_ISSUE_814_CONTROL/invocations"
    printf '%s\n' '{"verdict":"CHANGES_REQUIRED","summary":"La propuesta queda pendiente de decisión del operador.","findings":[{"severity":"MAJOR","location":"proposal.md","violated_requirement":"La propuesta requiere una decisión independiente antes de continuar.","expected_correction":"El operador debe decidir si autoriza la corrección propuesta antes de continuar."}]}'
    ;;
  *) printf '%s\n' 'COMPLETE' ;;
esac'''


def _config(code: str) -> AppConfig:
    invocation = CliInvocationConfig(args=["-c", code, "{prompt}"], prompt_transport="argument")
    return AppConfig(
        providers={
            "codex": ProviderConfig(
                type="cli",
                command="/bin/sh",
                enabled=True,
                roles=["implementer", "reviewer"],
                invocation={"implementer": invocation, "reviewer": invocation},
            )
        }
    )


def _profiles() -> dict[str, dict[str, object]]:
    return {
        role: {
            "agent_id": "codex",
            "provider_id": "codex",
            "harness_id": "codex",
            "model_id": "issue-814-controlled-executor",
            "effort": "minimal",
            "workflows": [
                "$minime-request-normalizer",
                "$openspec-explore",
                "$openspec-propose",
                "$openspec-verify",
            ],
            "skills": ["openspec-explore", "openspec-propose"],
        }
        for role in ("thinking", "execution", "independent_review", "fallback")
    }


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _prepare_repo(root: Path, project_id: str) -> None:
    root.mkdir(parents=True)
    (root / "openspec").mkdir()
    (root / "openspec/config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")
    workflows = root / ".agent/workflows"
    workflows.mkdir(parents=True)
    for name in ("minime-request-normalizer", "opsx-explore", "opsx-propose", "opsx-verify"):
        (workflows / f"{name}.md").write_text(f"# {name}\n", encoding="utf-8")
    (root / "README.md").write_text("private issue 814 fixture\n", encoding="utf-8")
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "issue-814-fixture")
    _git(root, "config", "user.email", "issue-814-fixture@example.invalid")
    (root / ".minime-managed-project.json").write_text(
        json.dumps(
            {
                "project_id": project_id,
                "canonical_repository_identity": f"private/{project_id}",
            }
        ),
        encoding="utf-8",
    )
    _git(root, "add", ".")
    _git(root, "commit", "-m", "private issue 814 fixture")
    _git(root, "remote", "add", "origin", f"https://github.com/private/{project_id}.git")


def _issue(number: int, title: str) -> dict[str, object]:
    return {
        "number": number,
        "title": title,
        "body": "Feature: isolated propose\n\nScenario: native proposal\nGiven two authorized projects\nWhen the scheduler dispatches Propose\nThen each worktree owns its proposal",
        "labels": [],
        "state": "open",
        "created_at": "2026-12-25T00:00:00Z",
        "updated_at": "2026-12-25T00:00:00Z",
        "html_url": f"https://github.com/private/mini-me/issues/{number}",
    }


def _prepare_projects(manager: DatabaseSessionManager, roots: dict[str, Path]) -> None:
    with manager.session() as session:
        uow = PostgresPersistenceUnitOfWork(session)
        for project_id, root in roots.items():
            repo = f"private/{project_id}"
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name=project_id,
                    repository=repo,
                    provider_connections={
                        "tickets": {"provider_id": "github", "auth_mode": "environment_app", "repository_url": repo},
                        "git_pr": {"provider_id": "github", "auth_mode": "environment_app", "repository_url": repo},
                    },
                    agent_profiles=_profiles(),
                execution_policy={"is_executor": True, "max_review_rounds": 1},
                )
            )
            uow.project_managed_repository_bindings.save(
                ProjectManagedRepositoryBinding(
                    project_id=project_id,
                    canonical_repository_identity=f"github.com/{repo}",
                    managed_repository_root=str(root),
                    worktree_parent_dir=str(root / ".minime/worktrees"),
                )
            )
        session.commit()


def _cleanup(manager: DatabaseSessionManager, project_ids: tuple[str, str]) -> None:
    with manager.session() as session:
        run_ids = session.scalars(
            select(OrchestrationRunModel.id).where(OrchestrationRunModel.project_id.in_(project_ids))
        ).all()
        session.execute(delete(OrchestrationStageEventModel).where(OrchestrationStageEventModel.run_id.in_(run_ids)))
        claim_filters = [
            claim_key
            for project_id in project_ids
            for claim_key in (
                RecoveryClaimModel.claim_key.like(f"dispatch:{project_id}:%"),
                RecoveryClaimModel.claim_key.like(f"dispatch:project:{project_id}:%"),
            )
        ]
        claim_filters.extend(RecoveryClaimModel.claim_key.like(f"%{run_id}%") for run_id in run_ids)
        if claim_filters:
            session.execute(delete(RecoveryClaimModel).where(or_(*claim_filters)))
        session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectManagedRepositoryBindingModel).where(ProjectManagedRepositoryBindingModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))
        session.commit()


def test_real_scheduler_propose_isolated_across_projects(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    database_url = os.environ["MINIME_ISSUE_814_DATABASE_URL"]
    effective_database_url = os.environ.get("MINIME_DATABASE_URL")
    assert effective_database_url, "the scheduler database URL must be explicit"
    manager = DatabaseSessionManager(database_url)
    parsed = make_url(database_url)
    assert make_url(effective_database_url) == parsed
    assert parsed.host == "127.0.0.1"
    assert parsed.port == 15433
    assert re.fullmatch(r"minime_814_[0-9]+", parsed.database or "")
    with manager.session() as session:
        destination = session.execute(
            text("select current_database(), inet_server_addr()::text, inet_server_port()")
        ).one()
        assert destination[0] == parsed.database
        assert destination[1]
        assert destination[2] == 5432

    run_token = uuid4().hex[:12]
    project_a = f"issue-814-a-{run_token}"
    project_b = f"issue-814-b-{run_token}"
    roots = {project_a: tmp_path / "repo-a", project_b: tmp_path / "repo-b"}
    for project_id, root in roots.items():
        _prepare_repo(root, project_id)
    project_ids = tuple(roots)
    issue_a_number = 1401000 + int(run_token[:4], 16) % 1000
    issue_b_number = issue_a_number + 1
    issues = {
        project_a: [_issue(issue_a_number, "A proposal")],
        project_b: [_issue(issue_b_number, "B proposal")],
    }
    control = tmp_path / "control"
    control.mkdir()
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv("MINIME_ISSUE_814_CONTROL", str(control))
    source_change = str(Path(__file__).parents[1] / "openspec/changes/issue-816-admision-sin-rotacion")
    (control / "invocations").touch()
    executor = (
        _EXECUTOR.replace("$MINIME_ISSUE_814_SOURCE_CHANGE", source_change)
        .replace("$MINIME_ISSUE_814_CONTROL", str(control))
        .replace("__ISSUE_814_B_NUMBER__", str(issue_b_number))
    )
    config = _config(executor)
    strict_results: list[tuple[str, str | None]] = []
    original_validate = OpenSpecAdapter.validate_change_strict

    def observed_validate(adapter, change_name: str, worktree_path: Path):
        result = original_validate(adapter, change_name, worktree_path)
        strict_results.append((change_name, result.get("status")))
        return result

    monkeypatch.setattr(OpenSpecAdapter, "validate_change_strict", observed_validate)
    monkeypatch.setattr("minime.services.agent_runner.load_config", lambda: config)
    original_runner = CliAgentRunner.for_project_profiles

    config_value = config

    def configured_runner(cls, project_profiles, *, config=None, capacity_service=None, **kwargs):
        return original_runner(
            project_profiles,
            config=config or config_value,
            capacity_service=None,
            **kwargs,
        )

    monkeypatch.setattr(CliAgentRunner, "for_project_profiles", classmethod(configured_runner))
    adapters = {project_id: _LocalIssueAdapter(items) for project_id, items in issues.items()}

    def acquire(_registry, project, _responsibility):
        return _AdapterLease(adapters[project.project_id])

    monkeypatch.setattr("minime.services.github_adapter_registry.GitHubAdapterRegistry.acquire", acquire)
    # Keep A's durable proposal-review decision gate observable before B is
    # admitted.  B's Propose invocation also waits on the same barrier.
    _prepare_projects(manager, {project_a: roots[project_a]})
    with manager.session() as session:
        stored_policy = session.get(ProjectModel, project_a).execution_policy
        assert stored_policy.get("max_review_rounds") == 1
    observed: dict[str, OrchestrationRunModel] = {}
    reached = threading.Event()
    a_review_observed = threading.Event()
    b_review_while_a_pending = threading.Event()
    observation_sequence: list[str] = []
    allow_b_propose = control / "allow-b-propose"

    def observe() -> None:
        deadline = time.time() + 120
        while time.time() < deadline:
            with manager.session() as session:
                runs = session.scalars(
                    select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))
                ).all()
                observed.clear()
                observed.update({run.project_id: run for run in runs})
                a_review_event = False
                if project_a in observed:
                    review_events = session.scalars(
                        select(OrchestrationStageEventModel).where(
                            OrchestrationStageEventModel.run_id == observed[project_a].id,
                            OrchestrationStageEventModel.event_type == "STAGE_INVOCATION_COMPLETED",
                            OrchestrationStageEventModel.from_stage == "PROPOSAL_REVIEW",
                        )
                    ).all()
                    a_review_event = any(
                        (event.evidence_references or {}).get("result", {}).get("status")
                        == "changes_required"
                        for event in review_events
                    )
                a_run = observed.get(project_a)
                a_waiting_for_decision = bool(
                    a_run
                    and a_run.current_stage == "PROPOSAL_REVIEW"
                    and a_run.human_gate == "NEEDS_HUMAN"
                    and a_run.stop_details.get("proposal_review", {}).get("status")
                    == "changes_required"
                )
                a_ready = a_review_event and a_waiting_for_decision
                if a_ready and not a_review_observed.is_set():
                    observation_sequence.append("A_REVIEW_OBSERVED")
                    a_review_observed.set()
                    allow_b_propose.touch()
                    observation_sequence.append("B_ENABLED")
                if (
                    len(observed) == 2
                    and a_ready
                    and observed[project_b].stop_details.get("proposal_review", {}).get("status")
                    == "changes_required"
                ):
                    observation_sequence.append("B_REVIEW_WHILE_A_PENDING")
                    b_review_while_a_pending.set()
                    reached.set()
                    return
            time.sleep(0.1)

    monitor = threading.Thread(target=observe, daemon=True)
    try:
        monitor.start()
        # The first sweep admits; the following sweeps deliver the durable
        # stage dispatches through the existing independent worker path.
        for _ in range(10):
            cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=1)
            if a_review_observed.wait(timeout=0.5):
                break
        assert a_review_observed.is_set(), (
            "A did not reach its persisted proposal-review gate: "
            + repr({key: (value.current_stage, value.human_gate, value.stop_details) for key, value in observed.items()})
        )
        _prepare_projects(manager, {project_b: roots[project_b]})
        for _ in range(4):
            cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=1)
        monitor.join(timeout=5)
        with manager.session() as debug_session:
            debug_events = debug_session.scalars(
                select(OrchestrationStageEventModel).where(
                    OrchestrationStageEventModel.run_id.in_([run.id for run in observed.values()])
                )
            ).all()
        assert reached.is_set(), (
            "the bounded scheduler sweep did not produce the expected Propose states: "
            + repr({key: (value.current_stage, value.human_gate, value.stop_details) for key, value in observed.items()})
            + repr([(event.event_type, event.from_stage, event.to_stage, event.evidence_references) for event in debug_events])
        )
        assert set(observed) == set(project_ids)
        a_run = observed[project_a]
        b_run = observed[project_b]
        assert a_run.id != b_run.id
        assert a_review_observed.is_set()
        assert b_review_while_a_pending.is_set()
        assert observation_sequence == [
            "A_REVIEW_OBSERVED",
            "B_ENABLED",
            "B_REVIEW_WHILE_A_PENDING",
        ]
        assert a_run.stop_details["proposal_review"]["status"] == "changes_required"
        assert b_run.stop_details["proposal_review"]["status"] == "changes_required"
        assert a_run.stop_details["proposal_review"]["verdict"] == "CHANGES_REQUIRED"
        assert b_run.stop_details["proposal_review"]["verdict"] == "CHANGES_REQUIRED"
        assert a_run.stop_details["proposal_review"]["verdict"] != "READY_TO_MERGE"
        assert b_run.stop_details["proposal_review"]["verdict"] != "READY_TO_MERGE"
        assert a_run.current_stage == "PROPOSAL_REVIEW"
        assert a_run.human_gate == "NEEDS_HUMAN"
        assert a_run.stop_details["proposal_review"]["status"] == "changes_required"
        assert a_run.is_active and b_run.is_active
        assert (roots[project_a] / ".minime/worktrees").exists()
        assert (roots[project_b] / ".minime/worktrees").exists()
        with manager.session() as session:
            events = session.scalars(
                select(OrchestrationStageEventModel).where(
                    OrchestrationStageEventModel.run_id.in_([a_run.id, b_run.id])
                )
            ).all()
            assert {event.run_id for event in events} == {a_run.id, b_run.id}
            assert session.scalars(
                select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))
            ).all().__len__() == 2
        assert {name for name, _status in strict_results} == {
            f"req-{issue_a_number}-a-proposal",
            f"req-{issue_b_number}-b-proposal",
        }
        assert all(status == "PASS" for _name, status in strict_results)
        invocations = (control / "invocations").read_text(encoding="utf-8").splitlines()
        assert not any(line.startswith(("apply-", "verify-")) for line in invocations)
        proposal_markers = [
            marker
            for root in roots.values()
            for marker in (root / ".minime/worktrees").glob("*/.issue-814-propose-invoked")
        ]
        assert len(proposal_markers) == 2
        assert all(not marker.with_name(".issue-814-apply-invoked").exists() for marker in proposal_markers)
        assert all(not marker.with_name(".issue-814-verify-invoked").exists() for marker in proposal_markers)
        print(
            "ISSUE_814_EVIDENCE "
            f"A_RUN={a_run.id} A=REVIEW_PENDING/CHANGES_REQUIRED "
            f"B_RUN={b_run.id} B=REVIEW_AFTER_A strict=A:B PASS/PASS "
            f"propose_invocations={len(proposal_markers)}"
        )
    finally:
        monitor.join(timeout=5)
        _cleanup(manager, project_ids)
