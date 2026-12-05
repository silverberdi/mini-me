from pathlib import Path
from unittest.mock import MagicMock

import pytest

from minime.services.agent_runner import AgentExecutionResult
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


class _CapturingRunner:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def resolve_workflow(self, *, worktree_path: Path, provider: str, operation: str, change_name: str):
        wf = MagicMock()
        wf.operation = operation
        wf.dispatch_command = f"/opsx-{operation} {change_name}"
        wf.workflow_sha256 = "sha"
        return wf

    def _profile_for(self, role: str, provider: str):
        return None

    async def run(self, **kwargs):
        self.prompts.append(kwargs.get("prompt_context", ""))
        return AgentExecutionResult(
            exit_code=0,
            stdout='{"verdict": "READY_TO_MERGE", "summary": "ok", "findings": []}',
            stderr="",
            timed_out=False,
            duration_ms=10,
            final_response_status="COMPLETE",
        )


@pytest.mark.asyncio
async def test_explore_and_review_prompts_enforce_scope_and_no_live_prod_checks(tmp_path: Path):
    runner = _CapturingRunner()
    coord = NativeOrchestrationCoordinator(
        uow_factory=lambda: MagicMock(),
        github_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=runner,
    )

    await coord._run_explore(
        worktree_path=tmp_path,
        provider="codex",
        issue_number=1,
        issue_title="Test",
        issue_body="Body",
    )
    await coord._run_proposal_review(
        worktree_path=tmp_path,
        provider="deepseek",
        change_name="test-change",
    )

    assert "internal contradictions" in runner.prompts[0]
    assert "HUMAN_REQUIRED" in runner.prompts[0]
    assert "NEVER emit findings requiring live verification against public production URLs before merge" in runner.prompts[1]
