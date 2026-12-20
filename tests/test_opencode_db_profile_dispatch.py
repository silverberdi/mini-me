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
from minime.domain.models import Event, OpenRouterPricingSnapshot, OrchestrationRun, ProviderHealth
from minime.services.opencode_budget import OpenCodeBudgetGate
from minime.services.opencode_budget_gateway import OpenCodeBudgetGateway
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.provider_health_service import ProviderHealthService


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
        assert budget_context.budget.max_cost_usd is None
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
        assert received[0]["body"]["model"] == (
            budget_context.budget.upstream_model or chosen_model
        )
        assert gw.request_log and gw.request_log[0].decision == "ALLOW"
        assert gw.request_log[0].model == chosen_model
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


@pytest.mark.asyncio
async def test_openrouter_readonly_refresh_reconciles_catalog_and_pricing_for_db_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api_key = "simulated-openrouter-key"
    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)

    app_config = AppConfig(
        projects={},
        providers={
            "opencode": ProviderConfig(type="cli", command="opencode", enabled=True),
            "openrouter": ProviderConfig(
                type="openai-compatible",
                enabled=False,
                base_url="https://openrouter.ai/api/v1",
                api_key_env="OPENROUTER_API_KEY",
                paid=True,
            ),
        },
    )
    monkeypatch.setattr("minime.config.load_config", lambda: app_config)
    monkeypatch.setattr("minime.services.provider_health_service.load_config", lambda: app_config)
    monkeypatch.setattr("minime.adapters.provider_adapter.load_config", lambda: app_config)

    saved_events: list[Event] = []
    saved_snapshots: list[OpenRouterPricingSnapshot] = []
    saved_health: dict[str, ProviderHealth] = {}
    saved_reservations: dict[str, object] = {}

    class ReservationsRepo:
        def get_by_idempotency_key(self, key: str):
            return saved_reservations.get(key)

        def save(self, reservation):
            saved_reservations[reservation.idempotency_key] = reservation

    project = SimpleNamespace(
        project_id="multiplo",
        agent_profiles={
            "thinking": {
                "agent_id": "opencode",
                "provider_id": "openrouter",
                "model_id": "openrouter/minimax/minimax-m4",
            }
        },
    )
    uow = SimpleNamespace(
        projects=SimpleNamespace(get_by_id=lambda pid: project if pid == "multiplo" else None),
        events=SimpleNamespace(
            save=lambda ev: saved_events.append(ev),
            list_events=lambda **_kw: list(saved_events),
        ),
        pricing_snapshots=SimpleNamespace(
            save=lambda snap: saved_snapshots.append(snap),
            list_by_model=lambda m: [s for s in saved_snapshots if s.routed_model_identity == m],
        ),
        provider_health=SimpleNamespace(
            get_by_provider=lambda p: saved_health.get(p),
            save=lambda h: saved_health.__setitem__(h.provider, h),
            list_all=lambda: list(saved_health.values()),
        ),
        capacity_windows=SimpleNamespace(save=MagicMock()),
        budget_reservations=ReservationsRepo(),
        session=SimpleNamespace(get_bind=lambda: object()),
        commit=MagicMock(),
    )

    catalog_payload = {
        "data": [
            {
                "id": "minimax/minimax-m4",
                "pricing": {
                    "prompt": "0.0000008",
                    "completion": "0.0000031",
                    "input_cache_read": "0.00000005",
                },
            }
        ]
    }
    key_payload = {
        "data": {
            "limit": 15,
            "limit_remaining": 1.6221446709999991,
            "usage": 13.377855329,
            "effective_budget": {
                "scope": "key_limit",
                "limit_usd": 15,
                "spend_usd": 13.377855329,
                "remaining_usd": 1.6221446709999991,
            },
        }
    }

    real_async_client = httpx.AsyncClient

    def _mock_client_factory(**kwargs):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/key"):
                return httpx.Response(200, json=key_payload)
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json=catalog_payload)
            return httpx.Response(404)

        return real_async_client(
            base_url=kwargs.get("base_url", "https://openrouter.ai/api/v1"),
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr("minime.adapters.provider_adapter.httpx.AsyncClient", _mock_client_factory)

    health_svc = ProviderHealthService(uow)
    ok = await health_svc.refresh_capacity_from_read_only_source(
        "openrouter",
        model="openrouter/minimax/minimax-m4",
        project_id="multiplo",
    )
    assert ok is True
    assert len(saved_events) == 1
    assert saved_events[0].payload["state"] == "AVAILABLE"
    assert saved_events[0].payload["model"] == "openrouter/minimax/minimax-m4"
    assert saved_events[0].payload["available_budget_usd"] == "1.6221446709999991"

    assert len(saved_snapshots) == 1
    snap = saved_snapshots[0]
    assert snap.is_verified is True
    assert snap.canonical_model_identity == "openrouter/minimax/minimax-m4"
    assert snap.routed_model_identity == "openrouter/minimax/minimax-m4"
    assert snap.prompt_price_per_token == Decimal("0.0000008")
    assert snap.output_price_per_token == Decimal("0.0000031")
    assert snap.source == "openrouter_catalog_api"

    # Second refresh with same price must not duplicate snapshots.
    ok_again = await health_svc.refresh_capacity_from_read_only_source(
        "openrouter",
        model="openrouter/minimax/minimax-m4",
        project_id="multiplo",
    )
    assert ok_again is True
    assert len(saved_snapshots) == 1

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
    assert budget_context.budget.canonical_model == "openrouter/minimax/minimax-m4"
    assert budget_context.budget.wire_model == "openrouter/minimax/minimax-m4"
    assert budget_context.budget.upstream_model == "minimax/minimax-m4"
    assert budget_context.budget.max_cost_usd is None
    assert budget_context.budget.prompt_price_per_token == Decimal("0.0000008")
    assert budget_context.budget.output_price_per_token == Decimal("0.0000031")

    # Restore real httpx.AsyncClient while exercising OpenCodeBudgetGateway -> local HTTP server.
    monkeypatch.setattr("minime.adapters.provider_adapter.httpx.AsyncClient", real_async_client)

    # Verify gateway validates profile identity (openrouter/minimax/minimax-m4),
    # rejects mismatched models, and forwards native id (minimax/minimax-m4) upstream.
    upstream_server, upstream_received = _start_simulated_provider()
    try:
        upstream_url = f"http://127.0.0.1:{upstream_server.server_address[1]}/v1"
        gate = OpenCodeBudgetGate(budget_context.budget)
        gw = OpenCodeBudgetGateway(
            gate=gate,
            upstream_base_url=upstream_url,
            api_key=api_key,
            allow_insecure_local_upstream=True,
        )
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="oc-gw-native-") as sock_dir:
            socket_path = os.path.join(sock_dir, "gw.sock")
            await gw.start(socket_path)
            try:
                async with httpx.AsyncClient(
                    transport=httpx.AsyncHTTPTransport(uds=socket_path)
                ) as client:
                    ok_resp = await client.post(
                        "http://opencode-gateway/chat/completions",
                        json={
                            "model": budget_context.budget.wire_model,
                            "messages": [{"role": "user", "content": "explore"}],
                            "max_tokens": 16,
                        },
                    )
                    bad_resp = await client.post(
                        "http://opencode-gateway/chat/completions",
                        json={
                            "model": "openrouter/other/model",
                            "messages": [{"role": "user", "content": "explore"}],
                            "max_tokens": 16,
                        },
                    )
            finally:
                await gw.close()
        assert ok_resp.status_code == 200
        assert len(upstream_received) == 1
        assert upstream_received[0]["body"]["model"] == "minimax/minimax-m4"
        assert bad_resp.status_code == 402
        assert bad_resp.json()["error"]["message"] == "MODEL_IDENTITY_MISMATCH"
        assert gw.request_log[0].decision == "ALLOW"
        assert gw.request_log[0].model == "openrouter/minimax/minimax-m4"
        assert gw.request_log[1].decision == "BLOCK"
    finally:
        upstream_server.shutdown()
        monkeypatch.setattr("minime.adapters.provider_adapter.httpx.AsyncClient", _mock_client_factory)

    # Fail-closed when catalog lacks valid pricing for the selected model.
    saved_events.clear()
    saved_snapshots.clear()
    catalog_payload["data"] = [{"id": "minimax/minimax-m4", "pricing": {}}]
    ok_no_price = await health_svc.refresh_capacity_from_read_only_source(
        "openrouter",
        model="openrouter/minimax/minimax-m4",
        project_id="multiplo",
    )
    assert ok_no_price is True
    assert saved_snapshots == []
    ctx_no_price, err_no_price = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
        uow, run, role="thinking", stage="EXPLORE"
    )
    assert ctx_no_price is None
    assert err_no_price == "OPENCODE_VERIFIED_MODEL_PRICE_MISSING_OR_MISMATCHED"

    # Fail-closed when catalog does not match the selected model id.
    saved_events.clear()
    catalog_payload["data"] = [{"id": "minimax/other-model", "pricing": {"prompt": "0.1", "completion": "0.1"}}]
    ok_missing = await health_svc.refresh_capacity_from_read_only_source(
        "openrouter",
        model="openrouter/minimax/minimax-m4",
        project_id="multiplo",
    )
    assert ok_missing is False
    ctx_missing, err_missing = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
        uow, run, role="thinking", stage="EXPLORE"
    )
    assert ctx_missing is None
    assert err_missing == "OPENCODE_MODEL_CAPACITY_EVIDENCE_MISSING_OR_STALE"


@pytest.mark.asyncio
async def test_openrouter_unlimited_key_falls_back_to_account_credits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "simulated-unlimited-key")
    app_config = AppConfig(
        projects={},
        providers={
            "openrouter": ProviderConfig(
                type="openai-compatible",
                enabled=False,
                base_url="https://openrouter.ai/api/v1",
                api_key_env="OPENROUTER_API_KEY",
                paid=True,
            ),
        },
    )
    monkeypatch.setattr("minime.config.load_config", lambda: app_config)
    monkeypatch.setattr("minime.adapters.provider_adapter.load_config", lambda: app_config)

    real_async_client = httpx.AsyncClient

    def _mock_client_factory(**kwargs):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/key"):
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "limit": None,
                            "limit_remaining": None,
                            "usage": 13.422033729,
                            "effective_budget": None,
                        }
                    },
                )
            if request.url.path.endswith("/models"):
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "minimax/minimax-m4",
                                "pricing": {"prompt": "0.0000008", "completion": "0.0000031"},
                            }
                        ]
                    },
                )
            if request.url.path.endswith("/credits"):
                return httpx.Response(
                    200,
                    json={"data": {"total_credits": 30, "total_usage": 13.422033729}},
                )
            return httpx.Response(404)

        return real_async_client(
            base_url=kwargs.get("base_url", "https://openrouter.ai/api/v1"),
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr("minime.adapters.provider_adapter.httpx.AsyncClient", _mock_client_factory)

    from minime.adapters.provider_adapter import get_provider_adapter

    adapter = get_provider_adapter("openrouter", config=app_config)
    obs = await adapter.read_capacity_observation(
        timeout_seconds=10.0, selected_model="openrouter/minimax/minimax-m4"
    )
    assert obs.ordinary_usage_allowed is True
    assert obs.quota_scope == "openrouter_account_credits"
    assert obs.available_budget_usd == Decimal("16.577966271")


@pytest.mark.asyncio
async def test_opencode_without_explicit_cap_does_not_block_on_informational_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api_key = "simulated-openrouter-key"
    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)
    app_config = AppConfig(
        projects={},
        providers={
            "opencode": ProviderConfig(type="cli", command="opencode", enabled=True),
            "openrouter": ProviderConfig(
                type="openai-compatible",
                enabled=False,
                base_url="https://openrouter.ai/api/v1",
                api_key_env="OPENROUTER_API_KEY",
                paid=True,
            ),
        },
    )
    monkeypatch.setattr("minime.config.load_config", lambda: app_config)
    monkeypatch.setattr("minime.adapters.provider_adapter.load_config", lambda: app_config)

    account = hashlib.sha256(api_key.encode()).hexdigest()
    now = datetime.now(UTC)
    snapshot = OpenRouterPricingSnapshot(
        snapshot_id="snap-no-cap",
        canonical_model_identity="openrouter/minimax/minimax-m4",
        routed_model_identity="openrouter/minimax/minimax-m4",
        prompt_price_per_token=Decimal("0.0000008"),
        output_price_per_token=Decimal("0.0000031"),
        additional_cost_per_request=Decimal("0"),
        source="openrouter_catalog_api",
        provider="openrouter",
        account_fingerprint=account,
        billing_origin="openrouter",
        observed_at=now,
    )
    saved_reservations: dict[str, object] = {}

    class ReservationsRepo:
        def get_by_idempotency_key(self, key: str):
            return saved_reservations.get(key)

        def save(self, reservation):
            saved_reservations[reservation.idempotency_key] = reservation

    project = SimpleNamespace(
        project_id="multiplo",
        agent_profiles={
            "thinking": {
                "agent_id": "opencode",
                "provider_id": "openrouter",
                "model_id": "openrouter/minimax/minimax-m4",
            }
        },
    )
    uow = SimpleNamespace(
        projects=SimpleNamespace(get_by_id=lambda pid: project if pid == "multiplo" else None),
        events=SimpleNamespace(
            list_events=lambda **_kw: [
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id="multiplo",
                    payload={
                        "provider": "openrouter",
                        "model": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": "provider_read_only_capacity",
                        "source_invocation_id": "probe-1",
                        "quota_scope": "openrouter_api_key_effective_budget",
                        "available_budget_usd": "0.01",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=60)).isoformat(),
                    },
                    timestamp=now,
                )
            ]
        ),
        pricing_snapshots=SimpleNamespace(list_by_model=lambda _m: [snapshot]),
        budget_reservations=ReservationsRepo(),
        session=SimpleNamespace(get_bind=lambda: object()),
        commit=MagicMock(),
    )
    run = SimpleNamespace(
        project_id="multiplo",
        run_id="run-no-cap",
        change_name="change-254",
        active_job_id="job-no-cap",
    )
    budget_ctx, denial = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
        uow, run, role="thinking", stage="EXPLORE"
    )
    assert denial is None
    assert budget_ctx is not None
    assert budget_ctx.budget.max_cost_usd is None
    assert saved_reservations["opencode-stage:run-no-cap:EXPLORE:thinking"].reserved_amount_usd == Decimal("0")

    gate = OpenCodeBudgetGate(budget_ctx.budget)
    decision, payload = await gate.reserve_before_send(
        json.dumps(
            {
                "model": "openrouter/minimax/minimax-m4",
                "messages": [{"role": "user", "content": "x" * 2000}],
                "max_tokens": 32000,
            }
        ).encode()
    )
    assert decision.allowed is True
    assert payload is not None

    mismatch, _ = await gate.reserve_before_send(
        json.dumps(
            {
                "model": "openrouter/other/model",
                "messages": [{"role": "user", "content": "hi"}],
            }
        ).encode()
    )
    assert mismatch.allowed is False
    assert mismatch.reason == "MODEL_IDENTITY_MISMATCH"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "state,ordinary_allowed,available_budget,quota_scope",
    [
        ("UNKNOWN", None, None, None),
        ("EXHAUSTED", False, "0", "openrouter_account_credits"),
    ],
)
async def test_opencode_without_explicit_cap_allows_unknown_or_zero_informational_balance_and_propagates_402(
    monkeypatch: pytest.MonkeyPatch,
    state: str,
    ordinary_allowed: bool | None,
    available_budget: str | None,
    quota_scope: str | None,
) -> None:
    import httpx

    from minime.services.opencode_budget_gateway import OpenCodeBudgetGateway

    api_key = "simulated-openrouter-key"
    account = hashlib.sha256(api_key.encode()).hexdigest()
    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)
    monkeypatch.setattr(
        "minime.config.load_config",
        lambda: AppConfig(
            projects={},
            providers={
                "opencode": ProviderConfig(type="cli", command="opencode", enabled=True),
                "openrouter": ProviderConfig(
                    type="openai-compatible",
                    enabled=False,
                    base_url="https://openrouter.ai/api/v1",
                    api_key_env="OPENROUTER_API_KEY",
                    paid=True,
                ),
            },
        ),
    )
    now = datetime.now(UTC)
    cap_event = SimpleNamespace(
        event_type=SimpleNamespace(value="PROVIDER_CAPACITY_OBSERVED"),
        payload={
            "provider": "openrouter",
            "model": "openrouter/minimax/minimax-m4",
            "account_fingerprint": account,
            "state": state,
            "ordinary_usage_allowed": ordinary_allowed,
            "source": "provider_read_only_capacity",
            "source_invocation_id": "probe-1",
            "quota_scope": quota_scope,
            "available_budget_usd": available_budget,
            "observed_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=60)).isoformat(),
        },
    )
    snapshot = SimpleNamespace(
        snapshot_id="snap-unknown-or-zero",
        is_verified=True,
        provider="openrouter",
        account_fingerprint=account,
        billing_origin="openrouter",
        canonical_model_identity="openrouter/minimax/minimax-m4",
        routed_model_identity="openrouter/minimax/minimax-m4",
        currency="USD",
        observed_at=now,
        prompt_price_per_token=Decimal("0.0000008"),
        output_price_per_token=Decimal("0.0000031"),
        additional_cost_per_request=Decimal("0"),
    )
    saved_reservations: dict[str, object] = {}

    class _ReservationRepo:
        def get_by_idempotency_key(self, key: str):
            return saved_reservations.get(key)

        def save(self, reservation):
            saved_reservations[reservation.idempotency_key] = reservation

    project = SimpleNamespace(
        project_id="multiplo",
        agent_profiles={
            "thinking": {
                "agent_id": "opencode",
                "provider_id": "openrouter",
                "model_id": "openrouter/minimax/minimax-m4",
            }
        },
    )
    uow = SimpleNamespace(
        projects=SimpleNamespace(get_by_id=lambda pid: project if pid == "multiplo" else None),
        jobs=SimpleNamespace(
            get_by_id=lambda jid: SimpleNamespace(
                job_id=jid, project_id="multiplo", change_name="change-254"
            ),
            list_by_project=lambda pid: [],
            save=lambda job: None,
        ),
        orchestration_runs=SimpleNamespace(save=lambda run: None),
        events=SimpleNamespace(list_events=lambda **kwargs: [cap_event]),
        pricing_snapshots=SimpleNamespace(list_by_model=lambda model: [snapshot]),
        budget_reservations=_ReservationRepo(),
        session=SimpleNamespace(get_bind=lambda: object()),
        commit=lambda: None,
    )
    run = SimpleNamespace(
        project_id="multiplo",
        run_id="run-zero-or-unknown",
        change_name="change-254",
        active_job_id="job-zero-or-unknown",
    )
    budget_ctx, denial = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
        uow, run, role="thinking", stage="EXPLORE"
    )
    assert denial is None
    assert budget_ctx is not None
    assert budget_ctx.budget.max_cost_usd is None

    class _Upstream402Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, content, headers):
            del url, content, headers
            return httpx.Response(
                402,
                json={"error": {"message": "Insufficient credits. Add more credits on OpenRouter.", "code": 402}},
                headers={"content-type": "application/json"},
            )

    monkeypatch.setattr("minime.services.opencode_budget_gateway.httpx.AsyncClient", _Upstream402Client)
    gate = OpenCodeBudgetGate(budget_ctx.budget)
    decision, forward_payload = await gate.reserve_before_send(
        json.dumps(
            {
                "model": "openrouter/minimax/minimax-m4",
                "messages": [{"role": "user", "content": "hi"}],
                "max_tokens": 1000,
            }
        ).encode()
    )
    assert decision.allowed is True
    assert forward_payload is not None
    gateway = OpenCodeBudgetGateway(
        gate=gate,
        upstream_base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
    )
    status_code, raw_body, _ = await gateway._forward(
        "/chat/completions",
        forward_payload,
        decision,
    )
    assert status_code == 402
    assert b"Insufficient credits" in raw_body
