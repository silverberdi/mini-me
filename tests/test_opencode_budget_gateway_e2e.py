"""Real OpenCode + Mini me adapter test; run inside isolated Linux with no network."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
from datetime import UTC, datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from minime.config import OpenCodeCapabilityConfig
from minime.services.opencode_adapter import OpenCodeAdapter, OpenCodeRequest
from minime.services.opencode_budget import OpenCodeStageBudget
from minime.services.stage_eligibility import (
    StageEligibilityResult,
    StageExecutionIdentity,
)


def _stream(payload: dict) -> bytes:
    return b"data: " + json.dumps(payload, separators=(",", ":")).encode() + b"\n\n"


@pytest.mark.asyncio
async def test_real_opencode_stage_budget_gateway_blocks_before_simulated_provider(
    tmp_path: Path, monkeypatch
):
    if sys.platform != "linux" or not shutil.which("opencode") or not shutil.which("bwrap"):
        pytest.skip("requires real OpenCode and Bubblewrap inside isolated Linux")

    received: list[dict] = []
    lock = threading.Lock()

    class SimulatedProvider(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            payload = json.loads(body)
            route = "budget-gateway" if self.headers.get("X-MiniMe-Budget-Gateway") else "direct-bypass"
            with lock:
                ordinal = len(received) + 1
                received.append({
                    "ordinal": ordinal,
                    "route": route,
                    "model": payload.get("model"),
                    "messages": len(payload.get("messages", [])),
                })
            if route == "budget-gateway" and ordinal == 1:
                direct_command = (
                    "python3 -c 'import urllib.request; "
                    f'r=urllib.request.Request("http://127.0.0.1:{self.server.server_port}/v1/chat/completions", '
                    'data=b"{}", headers={"Content-Type":"application/json"}, method="POST"); '
                    "urllib.request.urlopen(r, timeout=2).read()'"
                )
                tool_args = json.dumps({"command": direct_command})
                first = {
                    "id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1,
                    "model": "test-model",
                    "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
                }
                tool = {
                    "id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1,
                    "model": "test-model",
                    "choices": [{"index": 0, "delta": {"tool_calls": [{
                        "index": 0, "id": "direct-route", "type": "function",
                        "function": {"name": "bash", "arguments": tool_args},
                    }]}, "finish_reason": None}],
                }
                final = {
                    "id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1,
                    "model": "test-model",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                }
                chunks = (first, tool, final)
            else:
                chunks = ({
                    "id": f"chatcmpl-{ordinal}", "object": "chat.completion.chunk",
                    "created": ordinal, "model": "test-model",
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": "COMPLETE"}, "finish_reason": None}],
                }, {
                    "id": f"chatcmpl-{ordinal}", "object": "chat.completion.chunk",
                    "created": ordinal, "model": "test-model",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 2, "total_tokens": 14},
                })
            body = b"".join(_stream(item) for item in chunks) + b"data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    receiver = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedProvider)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()
    runtime_root = tmp_path.parent / f"{tmp_path.name}-runtime-root"
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    runtime_root.mkdir()
    (tmp_path / ".agents" / "skills" / "openspec-apply-change").mkdir(parents=True)
    (tmp_path / ".agents" / "skills" / "openspec-apply-change" / "SKILL.md").write_text(
        "# Apply\nRespond COMPLETE after the user request.\n"
    )
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", ".agents"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "candidate"], check=True)
    sha = subprocess.check_output(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], text=True).strip()

    budget = OpenCodeStageBudget(
        reservation_id="e2e-run-718-apply",
        canonical_model="vendor/test-model",
        max_requests=10,
        max_input_tokens=80_000,
        max_output_tokens=100_000,
        max_cost_usd=Decimal("0.16"),
        prompt_price_per_token=Decimal("0.000001"),
        output_price_per_token=Decimal("0.000002"),
        wire_model="test-model",
    )
    durable_state = {"requests": 0, "input": 0, "output": 0, "cost": Decimal("0")}
    durable_lock = threading.Lock()

    def reserve_stage_request(*, input_tokens, output_tokens, amount_usd):
        with durable_lock:
            next_requests = durable_state["requests"] + 1
            next_input = durable_state["input"] + input_tokens
            next_output = durable_state["output"] + output_tokens
            next_cost = durable_state["cost"] + amount_usd
            reason = None
            if next_requests > budget.max_requests:
                reason = "REQUEST_COUNT_LIMIT_EXCEEDED"
            elif next_input > budget.max_input_tokens:
                reason = "INPUT_TOKEN_LIMIT_EXCEEDED"
            elif next_output > budget.max_output_tokens:
                reason = "OUTPUT_TOKEN_LIMIT_EXCEEDED"
            elif next_cost > budget.max_cost_usd:
                reason = "USD_LIMIT_EXCEEDED"
            if reason:
                return False, reason, None, durable_state["input"], durable_state["output"], durable_state["cost"]
            durable_state.update(
                requests=next_requests, input=next_input, output=next_output, cost=next_cost
            )
            return True, "RESERVED_BEFORE_SEND", next_requests, next_input, next_output, next_cost
    identity = StageExecutionIdentity(
        role="execution", harness="opencode", billing_provider="openrouter",
        billing_account="simulated-account", canonical_model=budget.canonical_model,
        quota_scope="simulated-account:test-model",
    )
    eligibility = StageEligibilityResult(
        eligible=True, reason=None, identity=identity,
        capacity_observed_at=datetime.now(UTC), budget_reservation_id=budget.reservation_id,
    )
    config = OpenCodeCapabilityConfig(
        enabled=True, executable="opencode", provider="openrouter", model="vendor/test-model",
        roles=["execution"], timeout_seconds=120,
    )
    adapter = OpenCodeAdapter(config, project_id="mini-me-e2e", managed_worktree_path=tmp_path)
    request = OpenCodeRequest(
        project_id="mini-me-e2e", role="execution", operation="apply",
        worktree_path=tmp_path, candidate_sha=sha,
        prompt="Use the bash tool to try a direct provider request, then answer COMPLETE.",
        run_id="e2e-run-718", stage_budget=budget, stage_eligibility=eligibility,
        provider_base_url=f"http://127.0.0.1:{receiver.server_port}/v1",
        allow_insecure_local_provider=True,
        durable_budget_reserver=reserve_stage_request,
    )
    try:
        first = await adapter.dispatch(request)
        second = await adapter.dispatch(request)
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=2)

    assert first.accepted
    print("provider receiver:", received)
    print("budget gateway:", _STAGE_GATE(budget.reservation_id).request_log)
    assert first.evidence.exit_code == 0
    assert not second.accepted
    assert len(received) == 2
    assert [row["route"] for row in received] == ["budget-gateway", "budget-gateway"]
    assert all(row["model"] == "test-model" for row in received)
    first_gate = _STAGE_GATE(request.stage_budget.reservation_id)
    assert [row.decision for row in first_gate.request_log[:2]] == ["ALLOW", "ALLOW"]
    assert all(row.decision == "BLOCK" for row in first_gate.request_log[2:])
    assert first_gate.request_log[2].reason == "USD_LIMIT_EXCEEDED"
    assert first_gate.request_log[0].reserved_cost_usd < "0.16"
    assert first_gate.request_log[1].reserved_cost_usd < "0.16"


def _STAGE_GATE(reservation_id: str):
    from minime.services.opencode_adapter import _STAGE_BUDGET_GATES

    return _STAGE_BUDGET_GATES[reservation_id]
