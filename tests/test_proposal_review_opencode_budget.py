"""Tests for OpenCode durable stage budget injection in PROPOSAL_REVIEW."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


def _make_coordinator() -> tuple[NativeOrchestrationCoordinator, dict]:
    captured: dict = {}

    class StubRunner:
        async def run(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                exit_code=0,
                status="SUCCEEDED",
                output='{"verdict": "READY_TO_MERGE", "summary": "Looks good", "findings": []}',
                stdout='{"verdict": "READY_TO_MERGE", "summary": "Looks good", "findings": []}',
                stderr="",
                raw_output='{"verdict": "READY_TO_MERGE", "summary": "Looks good", "findings": []}',
                response_output='{"verdict": "READY_TO_MERGE", "summary": "Looks good", "findings": []}',
                usage=None,
                provider_response_id=None,
            )

    coord = object.__new__(NativeOrchestrationCoordinator)
    coord.agent_runner = StubRunner()
    coord._configured_model = MagicMock(return_value="deepseek/deepseek-v4-pro")
    coord._compute_proposal_artifacts_hashes = MagicMock(return_value={"proposal.md": "abc"})
    coord._execution_is_successful = MagicMock(return_value=True)
    return coord, captured


@pytest.mark.asyncio
async def test_run_proposal_review_injects_opencode_stage_budget(tmp_path) -> None:
    change_dir = tmp_path / "openspec" / "changes" / "req-837"
    change_dir.mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Proposal\n", encoding="utf-8")

    coord, captured = _make_coordinator()
    sentinel_budget = object()
    sentinel_eligibility = object()
    sentinel_reserver = object()
    budget_ctx = SimpleNamespace(
        budget=sentinel_budget,
        eligibility=sentinel_eligibility,
        provider_base_url="https://api.deepseek.com",
        durable_reserver=sentinel_reserver,
    )
    run = SimpleNamespace(run_id="run-837-test", project_id="mini-me")
    uow = MagicMock()
    coord._prepare_opencode_stage_budget_context = AsyncMock(return_value=(run, budget_ctx, None))

    result = await coord._run_proposal_review(
        tmp_path,
        "opencode",
        "req-837",
        project_id="mini-me",
        uow=uow,
        run=run,
    )

    assert result["status"] == "approved"
    coord._prepare_opencode_stage_budget_context.assert_awaited_once_with(
        uow,
        run,
        provider="opencode",
        role="independent_review",
        stage="PROPOSAL_REVIEW",
    )
    assert captured["run_id"] == "run-837-test"
    assert captured["stage_budget"] is sentinel_budget
    assert captured["stage_eligibility"] is sentinel_eligibility
    assert captured["provider_base_url"] == "https://api.deepseek.com"
    assert captured["durable_budget_reserver"] is sentinel_reserver


@pytest.mark.asyncio
async def test_run_proposal_review_fails_closed_on_budget_error(tmp_path) -> None:
    coord, captured = _make_coordinator()
    run = SimpleNamespace(run_id="run-837-test", project_id="mini-me")
    uow = MagicMock()
    coord._prepare_opencode_stage_budget_context = AsyncMock(
        return_value=(run, None, "OPENCODE_STAGE_BUDGET_PREFLIGHT_FAILED")
    )

    result = await coord._run_proposal_review(
        tmp_path,
        "opencode",
        "req-837",
        project_id="mini-me",
        uow=uow,
        run=run,
    )

    assert result["status"] == "provider_error"
    assert result["error"] == "OPENCODE_STAGE_BUDGET_PREFLIGHT_FAILED"
    assert captured == {}


def test_resolve_opencode_capability_ignores_disabled_yaml_default() -> None:
    from minime.config import OpenCodeCapabilityConfig, ProjectConfig, ProviderConfig

    cfg = SimpleNamespace(
        projects={
            "mini-me": ProjectConfig(
                project_id="mini-me",
                repository="silverberdi/mini-me",
                opencode=OpenCodeCapabilityConfig(enabled=False),
            )
        },
        providers={
            "deepseek": ProviderConfig(api_key_env="DEEPSEEK_API_KEY", base_url="https://api.deepseek.com"),
            "opencode": ProviderConfig(enabled=True, command="opencode"),
        },
    )
    project = SimpleNamespace(
        agent_profiles={
            "independent_review": {
                "agent_id": "opencode",
                "harness_id": "opencode",
                "provider_id": "deepseek",
                "model_id": "deepseek/deepseek-v4-pro",
            }
        }
    )
    uow = SimpleNamespace(projects=SimpleNamespace(get_by_id=lambda pid: project if pid == "mini-me" else None))

    cap = NativeOrchestrationCoordinator._resolve_opencode_capability(
        uow, "mini-me", role="independent_review", runtime_config=cfg
    )

    assert cap is not None
    assert cap.enabled is True
    assert cap.provider == "deepseek"
    assert cap.model == "deepseek/deepseek-v4-pro"
    assert cap.api_key_env == "DEEPSEEK_API_KEY"

