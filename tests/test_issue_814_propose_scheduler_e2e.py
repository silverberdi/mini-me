"""Private scheduler proof for #814: Propose stays isolated per project."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, make_url, select, text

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
    mkdir -p "openspec/changes/$change"
    cp -R "$MINIME_ISSUE_814_SOURCE_CHANGE/." "openspec/changes/$change/"
    touch .issue-814-propose-invoked
    printf '%s\n' "propose-$PWD-$change" >> "$MINIME_ISSUE_814_CONTROL/invocations"
    printf '%s\n' 'COMPLETE'
    ;;
  *"Assess this Request's implementation complexity"*)
    printf '%s\n' '{"complexity":"high","evidence":"The proposal remains at independent review"}'
    ;;
  *"You are the independent read-only proposal reviewer"*)
    printf '%s\n' "review-$PWD" >> "$MINIME_ISSUE_814_CONTROL/invocations"
    printf '%s\n' 'COMPLETE'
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


def _prepare_repo(root: Path) -> None:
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
                "project_id": f"issue-814-{root.name[-1]}",
                "canonical_repository_identity": f"private/issue-814-{root.name[-1]}",
            }
        ),
        encoding="utf-8",
    )
    _git(root, "add", ".")
    _git(root, "commit", "-m", "private issue 814 fixture")
    _git(root, "remote", "add", "origin", f"https://github.com/private/issue-814-{root.name[-1]}.git")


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
            repo = f"private/issue-814-{project_id[-1]}"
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
                    execution_policy={"is_executor": True},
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
        session.execute(
            delete(RecoveryClaimModel).where(
                RecoveryClaimModel.claim_key.like("dispatch:issue-814-%")
                | RecoveryClaimModel.claim_key.like("dispatch:project:issue-814-%")
            )
        )
        session.execute(delete(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectManagedRepositoryBindingModel).where(ProjectManagedRepositoryBindingModel.project_id.in_(project_ids)))
        session.execute(delete(ProjectModel).where(ProjectModel.id.in_(project_ids)))
        session.commit()


def test_real_scheduler_propose_isolated_across_projects(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    database_url = os.environ["MINIME_ISSUE_814_DATABASE_URL"]
    manager = DatabaseSessionManager(database_url)
    parsed = make_url(database_url)
    assert parsed.database != "minime_test"
    with manager.session() as session:
        assert session.execute(text("select current_database()")) .scalar_one() == parsed.database

    roots = {"issue-814-a": tmp_path / "repo-a", "issue-814-b": tmp_path / "repo-b"}
    for root in roots.values():
        _prepare_repo(root)
    project_ids = tuple(roots)
    issues = {
        "issue-814-a": [_issue(1401, "A proposal")],
        "issue-814-b": [_issue(1402, "B proposal")],
    }
    control = tmp_path / "control"
    control.mkdir()
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv("MINIME_ISSUE_814_CONTROL", str(control))
    source_change = str(Path(__file__).parents[1] / "openspec/changes/issue-816-admision-sin-rotacion")
    (control / "invocations").touch()
    executor = _EXECUTOR.replace("$MINIME_ISSUE_814_SOURCE_CHANGE", source_change).replace(
        "$MINIME_ISSUE_814_CONTROL", str(control)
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
    _cleanup(manager, project_ids)
    _prepare_projects(manager, roots)
    observed: dict[str, OrchestrationRunModel] = {}
    reached = threading.Event()

    def observe() -> None:
        deadline = time.time() + 120
        while time.time() < deadline:
            with manager.session() as session:
                runs = session.scalars(
                    select(OrchestrationRunModel).where(OrchestrationRunModel.project_id.in_(project_ids))
                ).all()
                observed.clear()
                observed.update({run.project_id: run for run in runs})
                if (
                    len(observed) == 2
                    and observed["issue-814-a"].current_stage == "PROPOSAL_REVIEW"
                    and observed["issue-814-b"].current_stage == "PROPOSAL_REVIEW"
                    and observed["issue-814-a"].stop_details.get("proposal_review", {}).get("status") == "invalid_response"
                    and observed["issue-814-b"].stop_details.get("proposal_review", {}).get("status") == "invalid_response"
                ):
                    reached.set()
                    return
            time.sleep(0.1)

    monitor = threading.Thread(target=observe, daemon=True)
    try:
        monitor.start()
        # The first sweep admits; the following sweeps deliver the durable
        # stage dispatches through the existing independent worker path.
        cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=1)
        cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=1)
        cli_main.scheduler_run_cmd(poll_interval=1, max_iterations=1)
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
        a_run = observed["issue-814-a"]
        b_run = observed["issue-814-b"]
        assert a_run.id != b_run.id
        assert a_run.stop_details["proposal_review"]["status"] == "invalid_response"
        assert b_run.stop_details["proposal_review"]["status"] == "invalid_response"
        assert a_run.current_stage == "PROPOSAL_REVIEW"
        assert b_run.current_stage == "PROPOSAL_REVIEW"
        assert a_run.is_active and b_run.is_active
        assert (roots["issue-814-a"] / ".minime/worktrees").exists()
        assert (roots["issue-814-b"] / ".minime/worktrees").exists()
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
            "req-1401-a-proposal",
            "req-1402-b-proposal",
        }
        assert all(status == "PASS" for _name, status in strict_results)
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
            f"A_RUN={a_run.id} A=PROPOSAL_REVIEW/NEEDS_HUMAN "
            f"B_RUN={b_run.id} B=PROPOSAL_REVIEW/NEEDS_HUMAN strict=A:B PASS/PASS "
            f"propose_invocations={len(proposal_markers)}"
        )
    finally:
        monitor.join(timeout=5)
        _cleanup(manager, project_ids)
