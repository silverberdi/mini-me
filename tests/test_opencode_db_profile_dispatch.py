"""Focused tests for #718: resolve OpenCode stage capability from DB project profile without YAML."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from minime.adapters.provider_adapter import get_provider_adapter
from minime.config import AppConfig, ProviderConfig
from minime.domain.enums import EventType, OrchestrationStage
from minime.domain.models import Event, OpenRouterPricingSnapshot, OrchestrationRun
from minime.services.opencode_budget import OpenCodeBudgetGate
from minime.services.opencode_budget_gateway import OpenCodeBudgetGateway
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


def _make_uow(
    *,
    project_id: str,
    agent_profiles: dict | None,
    provider: str,
    model: str,
    api_key: str,
    include_capacity: bool = True,
):
    now = datetime.now(UTC)
    account_fingerprint = hashlib.sha256(api_key.encode()).hexdigest()
    adapter = get_provider_adapter(provider)
    events = []
    if include_capacity:
        events.append(
            Event(
                event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                project_id=project_id,
                change_id="req-254",
                payload={
                    "provider": provider,
                    "model": model,
                    "account_fingerprint": account_fingerprint,
                    "state": "AVAILABLE",
                    "ordinary_usage_allowed": True,
                    "source": adapter.capacity_source_signal.value,
                    "source_invocation_id": "cap-read-1",
                    "quota_scope": f"simulated:{provider}:{model}",
                    "available_budget_usd": "100.00",
                    "observed_at": now.isoformat(),
                    "expires_at": (now + timedelta(seconds=45)).isoformat(),
                },
            )
        )
    snapshot = OpenRouterPricingSnapshot(
        snapshot_id="snap-1",
        canonical_model_identity=model,
        routed_model_identity=model,
        prompt_price_per_token=Decimal("0.000001"),
        output_price_per_token=Decimal("0.000002"),
        source="operator_verified",
        provider=provider,
        account_fingerprint=account_fingerprint,
        billing_origin=provider,
        observed_at=now,
    )
    saved_reservations: dict[str, object] = {}

    class ReservationsRepo:
        def get_by_idempotency_key(self, key: str):
            return saved_reservations.get(key)

        def save(self, reservation):
            saved_reservations[reservation.idempotency_key] = reservation

    project = (
        SimpleNamespace(project_id=project_id, agent_profiles=agent_profiles)
        if agent_profiles is not None
        else None
    )
    return SimpleNamespace(
        projects=SimpleNamespace(get_by_id=lambda pid: project if pid == project_id else None),
        events=SimpleNamespace(list_events=lambda **_kw: list(events)),
        pricing_snapshots=SimpleNamespace(list_by_model=lambda _m: [snapshot]),
        budget_reservations=ReservationsRepo(),
        session=SimpleNamespace(get_bind=lambda: object()),
        commit=MagicMock(),
    )


def _start_simulated_provider():
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            received.append({"path": self.path, "body": body})
            resp = json.dumps(
                {
                    "id": "sim-1",
                    "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 4},
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, format, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, received


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "chosen_model",
    ["openrouter/minimax/minimax-m4", "openrouter/deepseek/deepseek-v4-pro"],
)
async def test_explore_resolves_db_profile_without_yaml_and_dispatches_via_gateway(
    monkeypatch: pytest.MonkeyPatch, chosen_model: str
) -> None:
    server, received = _start_simulated_provider()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        api_key = "simulated-openrouter-key"
        monkeypatch.setenv("OPENROUTER_API_KEY", api_key)

        app_config = AppConfig(
            projects={},
            providers={
                "opencode": ProviderConfig(type="cli", command="opencode", enabled=True),
                "openrouter": ProviderConfig(
                    type="openai-compatible",
                    enabled=False,
                    base_url=base_url,
                    api_key_env="OPENROUTER_API_KEY",
                    paid=True,
                ),
            },
        )
        monkeypatch.setattr("minime.config.load_config", lambda: app_config)

        uow = _make_uow(
            project_id="multiplo",
            agent_profiles={
                "thinking": {
                    "agent_id": "opencode",
                    "provider_id": "openrouter",
                    "model_id": chosen_model,
                }
            },
            provider="openrouter",
            model=chosen_model,
            api_key=api_key,
        )
        run = OrchestrationRun(
            run_id="run-254",
            project_id="multiplo",
            change_name="req-254",
            base_sha="base-sha",
            active_job_id="job-254",
            current_stage=OrchestrationStage.EXPLORING,
        )

        budget_context, denial = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
            uow, run, role="thinking", stage="EXPLORE"
        )
        assert denial is None and budget_context is not None
        assert budget_context.budget.canonical_model == chosen_model
        assert budget_context.budget.wire_model == chosen_model
        assert budget_context.budget.max_requests is None
        assert budget_context.budget.max_input_tokens is None
        assert budget_context.budget.max_output_tokens is None
        assert budget_context.budget.max_cost_usd == Decimal("100.00")
        assert budget_context.provider_base_url == base_url

        # Bypass durable SQL row lock in unit test while exercising real OpenCodeBudgetGate + Unix-socket gateway.
        gate = OpenCodeBudgetGate(budget_context.budget)
        gw = OpenCodeBudgetGateway(
            gate=gate,
            upstream_base_url=budget_context.provider_base_url,
            api_key=api_key,
            allow_insecure_local_upstream=True,
        )
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="oc-gw-") as sock_dir:
            socket_path = os.path.join(sock_dir, "gw.sock")
            await gw.start(socket_path)
            try:
                async with httpx.AsyncClient(
                    transport=httpx.AsyncHTTPTransport(uds=socket_path)
                ) as client:
                    resp = await client.post(
                        "http://opencode-gateway/chat/completions",
                        json={
                            "model": budget_context.budget.wire_model,
                            "messages": [{"role": "user", "content": "explore"}],
                            "max_tokens": 16,
                        },
                    )
            finally:
                await gw.close()
        assert resp.status_code == 200
        assert len(received) == 1
        assert received[0]["body"]["model"] == chosen_model
        assert gw.request_log and gw.request_log[0].decision == "ALLOW"
    finally:
        server.shutdown()


def test_resolve_opencode_stage_budget_fails_closed_on_missing_permissions_or_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api_key = "simulated-openrouter-key"
    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)

    def _cfg(opencode_enabled: bool = True):
        return AppConfig(
            projects={},
            providers={
                "opencode": ProviderConfig(type="cli", command="opencode", enabled=opencode_enabled),
                "openrouter": ProviderConfig(
                    type="openai-compatible",
                    enabled=False,
                    base_url="http://127.0.0.1:9/v1",
                    api_key_env="OPENROUTER_API_KEY",
                    paid=True,
                ),
            },
        )

    run = OrchestrationRun(
        run_id="run-254",
        project_id="multiplo",
        change_name="req-254",
        base_sha="base-sha",
        active_job_id="job-254",
        current_stage=OrchestrationStage.EXPLORING,
    )

    # 1. Missing project / non-opencode profile -> OPENCODE_PRIMARY_CAPABILITY_UNAVAILABLE
    monkeypatch.setattr("minime.config.load_config", lambda: _cfg(True))
    uow_missing = _make_uow(
        project_id="multiplo",
        agent_profiles=None,
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        api_key=api_key,
    )
    ctx, err = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
        uow_missing, run, role="thinking", stage="EXPLORE"
    )
    assert ctx is None and err == "OPENCODE_PRIMARY_CAPABILITY_UNAVAILABLE"

    # 2. Missing model_id in profile -> OPENCODE_PRIMARY_PROVIDER_CONFIGURATION_UNAVAILABLE
    uow_no_model = _make_uow(
        project_id="multiplo",
        agent_profiles={"thinking": {"agent_id": "opencode", "provider_id": "openrouter"}},
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        api_key=api_key,
    )
    ctx, err = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
        uow_no_model, run, role="thinking", stage="EXPLORE"
    )
    assert ctx is None and err == "OPENCODE_PRIMARY_PROVIDER_CONFIGURATION_UNAVAILABLE"

    # 3. Missing billing credential -> OPENCODE_BILLING_CREDENTIAL_MISSING
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    uow_valid = _make_uow(
        project_id="multiplo",
        agent_profiles={
            "thinking": {
                "agent_id": "opencode",
                "provider_id": "openrouter",
                "model_id": "openrouter/minimax/minimax-m4",
            }
        },
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        api_key=api_key,
    )
    ctx, err = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
        uow_valid, run, role="thinking", stage="EXPLORE"
    )
    assert ctx is None and err == "OPENCODE_BILLING_CREDENTIAL_MISSING"

    # 4. Missing capacity evidence -> OPENCODE_MODEL_CAPACITY_EVIDENCE_MISSING_OR_STALE
    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)
    uow_no_cap = _make_uow(
        project_id="multiplo",
        agent_profiles={
            "thinking": {
                "agent_id": "opencode",
                "provider_id": "openrouter",
                "model_id": "openrouter/minimax/minimax-m4",
            }
        },
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        api_key=api_key,
        include_capacity=False,
    )
    ctx, err = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
        uow_no_cap, run, role="thinking", stage="EXPLORE"
    )
    assert ctx is None and err == "OPENCODE_MODEL_CAPACITY_EVIDENCE_MISSING_OR_STALE"

    # 5. Global opencode disabled -> STAGE_AUTHORIZATION_MISSING
    monkeypatch.setattr("minime.config.load_config", lambda: _cfg(False))
    ctx, err = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
        uow_valid, run, role="thinking", stage="EXPLORE"
    )
    assert ctx is None and err == "STAGE_AUTHORIZATION_MISSING"
