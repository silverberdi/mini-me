from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from minime.services.agent_runner import CliAgentRunner
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


def _fake_jwt(exp: int, aud: str = "app_EMoamEEZ73f0CkXaXp7hrann") -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp, "aud": aud}).encode()).decode().rstrip("=")
    return f"{header}.{payload}.sig"


@pytest.mark.asyncio
async def test_ensure_fresh_codex_auth_skips_when_token_is_fresh(tmp_path: Path):
    auth = tmp_path / "auth.json"
    auth.write_text(
        json.dumps({"tokens": {"access_token": _fake_jwt(int(time.time()) + 7200), "refresh_token": "rt-1"}}),
        encoding="utf-8",
    )
    err = await CliAgentRunner._ensure_fresh_codex_auth(str(auth))
    assert err is None


@pytest.mark.asyncio
async def test_ensure_fresh_codex_auth_refreshes_expiring_token_atomically(tmp_path: Path):
    auth = tmp_path / "auth.json"
    auth.write_text(
        json.dumps({"tokens": {"access_token": _fake_jwt(int(time.time()) - 60), "refresh_token": "rt-old"}}),
        encoding="utf-8",
    )
    fake_resp = SimpleNamespace(
        status_code=200,
        text="{}",
        json=lambda: {"access_token": "new-at", "refresh_token": "rt-new"},
    )
    fake_client = AsyncMock()
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=False)
    fake_client.post = AsyncMock(return_value=fake_resp)

    with patch("httpx.AsyncClient", return_value=fake_client):
        err = await CliAgentRunner._ensure_fresh_codex_auth(str(auth))

    assert err is None
    updated = json.loads(auth.read_text(encoding="utf-8"))
    assert updated["tokens"]["access_token"] == "new-at"
    assert updated["tokens"]["refresh_token"] == "rt-new"
    assert "last_refresh" in updated


@pytest.mark.asyncio
async def test_ensure_fresh_codex_auth_reports_reused_refresh_token(tmp_path: Path):
    auth = tmp_path / "auth.json"
    auth.write_text(
        json.dumps({"tokens": {"access_token": _fake_jwt(int(time.time()) - 60), "refresh_token": "rt-used"}}),
        encoding="utf-8",
    )
    fake_resp = SimpleNamespace(
        status_code=401,
        text='{"error":{"code":"refresh_token_reused"}}',
    )
    fake_client = AsyncMock()
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=False)
    fake_client.post = AsyncMock(return_value=fake_resp)

    with patch("httpx.AsyncClient", return_value=fake_client):
        err = await CliAgentRunner._ensure_fresh_codex_auth(str(auth))

    assert err is not None
    assert "codex login --device-auth" in err


def test_apply_failure_error_never_uses_reviewer_fallback():
    empty_res = SimpleNamespace(preflight_error=None, error_message=None, stderr=[])
    assert NativeOrchestrationCoordinator._apply_failure_error(empty_res) == "Apply agent execution failed"

    auth_res = SimpleNamespace(
        preflight_error="codex_auth_expired",
        error_message=None,
        stderr=["refresh_token_reused"],
    )
    msg = NativeOrchestrationCoordinator._apply_failure_error(auth_res)
    assert "codex_auth_expired" in msg
    assert "refresh_token_reused" in msg


@pytest.mark.asyncio
async def test_code_review_includes_prior_findings_anti_ping_pong(tmp_path: Path):
    captured_prompts = []

    async def fake_run(**kwargs):
        captured_prompts.append(kwargs["prompt_context"])
        return SimpleNamespace(
            exit_code=0,
            timed_out=False,
            preflight_error=None,
            structured_output_missing=False,
            structured_output_too_large=False,
            response_output='{"verdict":"READY_TO_MERGE","summary":"Limpio.","findings":[]}',
            observed_cost_usd=0,
        )

    runner = MagicMock()
    runner.run = AsyncMock(side_effect=fake_run)
    runner._profile_for = MagicMock(return_value=None)
    coord = NativeOrchestrationCoordinator(
        uow_factory=MagicMock(),
        github_adapter=MagicMock(),
        worktree_manager=MagicMock(),
        agent_runner=runner,
    )
    coord._code_review_input = AsyncMock(return_value=("diff --git a/x b/x\n+ok", {}))

    res = await coord._run_code_review(
        tmp_path,
        "opencode",
        "req-146",
        prior_findings=[{"severity": "MAJOR", "location": "js/app.js", "expected_correction": "Keep terms visible"}],
    )
    assert res["verdict"] == "READY_TO_MERGE"
    assert len(captured_prompts) == 1
    assert "Prior round findings" in captured_prompts[0]
    assert "do NOT contradict or reverse a directive" in captured_prompts[0]
    assert "Keep terms visible" in captured_prompts[0]
