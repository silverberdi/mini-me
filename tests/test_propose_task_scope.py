from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.services.agent_runner import AgentExecutionResult, ResolvedWorkflow
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_propose_skills_and_config_forbid_post_apply_stages_in_tasks_md() -> None:
    for rel in (
        ".agent/skills/openspec-propose/SKILL.md",
        ".agents/skills/openspec-propose/SKILL.md",
        "openspec/config.yaml",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "CODE_REVIEW" in text, rel
        assert "POST_PR1_E2E_PENDING" in text, rel
        assert "DOC_CLOSING" in text, rel
        assert "test:e2e:staging" in text, rel


@pytest.mark.asyncio
async def test_run_propose_prompt_enforces_pre_pr_task_scope(tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    change_dir = worktree / "openspec" / "changes" / "req-697-demo"
    change_dir.mkdir(parents=True)
    for fname in ("proposal.md", "design.md", "tasks.md"):
        (change_dir / fname).write_text("ok", encoding="utf-8")

    captured: dict[str, str] = {}

    async def fake_run(*args, **kwargs):
        captured["prompt"] = kwargs["prompt_context"]
        return AgentExecutionResult(
            exit_code=0,
            timed_out=False,
            stdout=["ok"],
            stderr=[],
            duration_ms=10,
        )

    agent_runner = MagicMock()
    agent_runner.resolve_workflow.return_value = ResolvedWorkflow(
        provider="codex",
        operation="propose",
        workflow_name="opsx-propose",
        workflow_path=str(worktree / ".agent" / "workflows" / "opsx-propose.md"),
        workflow_sha256="abc",
        change_name="req-697-demo",
        dispatch_command="/opsx-propose",
    )
    agent_runner.run = AsyncMock(side_effect=fake_run)

    openspec_adapter = MagicMock()
    openspec_adapter.planning_status.return_value = {"status": "PASS", "pending": []}

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        ticket_adapter=MagicMock(),
        github_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=agent_runner,
        openspec_adapter=openspec_adapter,
    )

    await coordinator._run_propose(
        worktree_path=worktree,
        provider="codex",
        change_name="req-697-demo",
        issue_number=697,
        issue_title="Demo",
        issue_body="Body",
    )
    prompt = captured["prompt"]
    assert "Scope rule for tasks.md:" in prompt
    assert "CODE_REVIEW" in prompt
    assert "POST_PR1_E2E_PENDING" in prompt
    assert "test:e2e:staging" in prompt
