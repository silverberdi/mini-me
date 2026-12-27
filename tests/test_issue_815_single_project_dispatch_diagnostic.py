"""Focused private proof for the first scheduler handoff in issue 815."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from minime.api import app as app_module
from minime.cli import main as cli_main
from minime.db.models import OrchestrationRunModel
from minime.db.session import DatabaseSessionManager
from minime.services.agent_confinement import AgentProcessConfinement

from tests import test_issue_815_apply_verify_scheduler_e2e as e2e


pytestmark = pytest.mark.skipif(
    not all(os.environ.get(name) for name in e2e._REQUIRED_ENV),
    reason="Issue 815 private scheduler fixture environment is required",
)


def test_single_project_normalization_and_explore_handoff(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = os.environ["MINIME_TEST_DATABASE_URL"]
    manager = DatabaseSessionManager(database_url)
    e2e._assert_database_target(manager)
    nonce = uuid4().hex
    project_ids = (f"issue815-diagnostic-{nonce}",)
    root = tmp_path / "repo-a"
    subprocess.run(
        ["git", "clone", "--no-local", os.environ["MINIME_ISSUE_815_WORKTREE_A"], str(root)],
        check=True,
        capture_output=True,
        text=True,
    )
    repository = os.environ["MINIME_ISSUE_815_REPO_A"]
    subprocess.run(
        ["git", "-C", str(root), "remote", "set-url", "origin", f"https://github.com/{repository}.git"],
        check=True,
    )
    roots = {project_ids[0]: root}
    runtime_root = Path(f"/tmp/mini-me-issue815-diagnostic-{nonce}")
    runtime_root.mkdir(mode=0o700, exist_ok=True)
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv("MINIME_DATABASE_URL", database_url)
    monkeypatch.setenv("MINIME_ISSUE_815_EFFECTIVE_ACCOUNT", "issue815-effective-account")
    monkeypatch.setenv("MINIME_ISSUE_815_A_WORKTREE_TOKEN", "request-12-issue-814-private-a")
    monkeypatch.setattr(AgentProcessConfinement, "codex_auth_source", staticmethod(lambda _env=None: None))
    code = e2e._controlled_executor(
        nonce=nonce,
        block_a=False,
        fail_b_verify=False,
        source_change=Path(__file__).parents[1] / "openspec/changes/issue-815-apply-verify-isolation",
        log_root=runtime_root,
    )
    config = e2e._executor_config(code)
    import minime.services.agent_runner as agent_runner_module

    monkeypatch.setattr(agent_runner_module, "load_config", lambda: config)
    original_runner = agent_runner_module.CliAgentRunner.for_project_profiles

    def configured_runner(cls, project_profiles, *, config=None, capacity_service=None, **_kwargs):
        return original_runner(project_profiles, config=config_value, capacity_service=None)

    config_value = config
    monkeypatch.setattr(agent_runner_module.CliAgentRunner, "for_project_profiles", classmethod(configured_runner))
    e2e._configure_private_fetch_refs(monkeypatch, roots)
    e2e._prepare_projects(manager, project_ids, roots)
    adapter = e2e._LocalIssueAdapter(
        {
            "number": int(os.environ["MINIME_ISSUE_815_EXPECTED_ISSUE_A"]),
            "title": "Issue 814 private diagnostic A",
            "body": "Implement the isolated scheduler handoff for this authorized project.",
            "labels": [],
            "state": "open",
            "created_at": "2026-12-25T00:00:00Z",
            "updated_at": "2026-12-25T00:00:00Z",
            "html_url": f"https://github.com/{repository}/issues/12",
        }
    )

    def acquire(_registry, _project, _responsibility):
        return e2e._AdapterLease(adapter)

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
    try:
        cli_main.scheduler_run_cmd(poll_interval=0.5, max_iterations=60)
        with manager.session() as session:
            runs = session.scalars(select(OrchestrationRunModel).where(OrchestrationRunModel.project_id == project_ids[0])).all()
            assert len(runs) == 1
            events = e2e._stage_events(session, [runs[0].id])
            snapshot = [(event.from_stage, event.event_type, event.evidence_references) for event in events]
            assert any(event.event_type == "DISPATCH_WAITING" for event in events), snapshot
            assert any(event.event_type == "DISPATCH_COMMITTED" for event in events), snapshot
            explore_starts = [
                event for event in events
                if event.event_type == "STAGE_INVOCATION_STARTED" and event.from_stage == "EXPLORING"
            ]
            assert len(explore_starts) == 1, snapshot
            assert any(
                event.event_type in {"STAGE_INVOCATION_COMPLETED", "STAGE_INVOCATION_FAILED"}
                and event.from_stage == "EXPLORING"
                for event in events
            ), snapshot
            normalization = runs[0].stop_details.get("request_normalization", {})
            assert normalization.get("normalized_body")
            assert normalization.get("criteria")
            print(f"ISSUE_815_SINGLE_PROJECT run={runs[0].id} explore_attempt={explore_starts[0].evidence_references.get('attempt_id')}")
    finally:
        e2e._cleanup(manager, project_ids, roots, nonce)
        app_module.github_adapter_registry.close_all()
