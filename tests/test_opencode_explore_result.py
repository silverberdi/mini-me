"""Unit tests ensuring Explore prompt aligns with OpenCode terminal marker contract."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


@pytest.mark.asyncio
async def test_run_explore_prompt_requests_terminal_complete_marker(tmp_path: Path) -> None:
    captured: list[str] = []

    async def fake_run(**kwargs):
        captured.append(kwargs["prompt_context"])
        return SimpleNamespace(
            exit_code=0,
            timed_out=False,
            preflight_error=None,
            environment_error=False,
            final_response_status="COMPLETE",
            response_output="Summary\nCOMPLETE",
            workflow_handoff=None,
            cost_usd=0.0,
            usage={},
        )

    agent_runner = MagicMock()
    agent_runner.resolve_workflow.return_value = SimpleNamespace(
        dispatch_command="$openspec-explore",
        provider="opencode",
    )
    agent_runner.run = AsyncMock(side_effect=fake_run)

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=None,
        worktree_manager=MagicMock(),
        agent_runner=agent_runner,
    )

    res = await coordinator._run_explore(
        tmp_path,
        "opencode",
        26,
        "Logo",
        "Body",
    )

    assert res["status"] == "READY_TO_PROPOSE"
    assert len(captured) == 1
    assert "Do not emit a special success token" not in captured[0]
    assert "COMPLETE" in captured[0]
