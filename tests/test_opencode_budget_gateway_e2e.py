"""Real OpenCode + Mini me adapter test; run inside isolated Linux with no network."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from minime.adapters.provider_adapter import get_provider_adapter
from minime.config import (
    AppConfig,
    OpenCodeCapabilityConfig,
    OpenRouterConfig,
    ProjectConfig,
    ProviderConfig,
)
from minime.db.repository import PostgresBudgetReservationRepository, PostgresPersistenceUnitOfWork
from minime.domain.enums import EventType, ExternalActionType, OrchestrationStage
from minime.domain.models import Event, Job, OpenRouterPricingSnapshot, OrchestrationRun, Project
from minime.services.agent_runner import CliAgentRunner
from minime.services.opencode_adapter import OpenCodeAdapter, OpenCodeRequest
from minime.services.opencode_budget import (
    OpenCodeStageBudget,
    prepare_authorized_opencode_stage_budget,
)
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.stage_eligibility import (
    StageEligibilityResult,
    StageExecutionIdentity,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,model,key_env,use_yaml_project",
    [
        ("openrouter", "vendor/test-model", "TEST_OPENROUTER_API_KEY", True),
        ("deepseek", "deepseek/deepseek-flash", "TEST_DIRECT_PROVIDER_API_KEY", True),
        ("openrouter", "openrouter/minimax/minimax-m4", "TEST_OPENROUTER_API_KEY", False),
    ],
)
async def test_normal_coordinator_explore_uses_budget_gateway_for_registered_provider(
    tmp_path: Path, monkeypatch, provider: str, model: str, key_env: str, use_yaml_project: bool
):
    """Run the coordinator's native Explore method through real OpenCode and a local provider."""
    if sys.platform != "linux" or not shutil.which("opencode") or not shutil.which("bwrap"):
        pytest.skip("requires real OpenCode and Bubblewrap inside isolated Linux")
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("MINIME_TEST_DATABASE_URL must target isolated PostgreSQL")

    engine = create_engine(database_url, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id, job_id, snapshot_id, run_id = (str(uuid4()) for _ in range(4))
    account_key = "simulated-provider-key"
    account_fingerprint = hashlib.sha256(account_key.encode()).hexdigest()

    received: list[dict] = []

    class SimulatedProvider(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            payload = json.dumps(
                {"data": {"label": "sim", "usage": 0.0, "limit": 10.0, "limit_remaining": 10.0}}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            received.append(
                {
                    "model": payload.get("model"),
                    "gateway": self.headers.get("X-MiniMe-Budget-Gateway"),
                    "messages": payload.get("messages", []),
                }
            )
            ordinal = len(received)
            has_tool_result = any(
                message.get("role") == "tool" for message in payload.get("messages", [])
            )
            if ordinal == 1 and not has_tool_result:
                chunks = (
                    {
                        "id": f"explore-simulated-{ordinal}",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": payload.get("model"),
                        "choices": [
                            {"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}
                        ],
                    },
                    {
                        "id": f"explore-simulated-{ordinal}",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": payload.get("model"),
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "explore-tool",
                                            "type": "function",
                                            "function": {
                                                "name": "bash",
                                                "arguments": json.dumps(
                                                    {"command": "printf 'EXPLORE_TOOL_RAN\\n'"}
                                                ),
                                            },
                                        }
                                    ]
                                },
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": f"explore-simulated-{ordinal}",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": payload.get("model"),
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                        "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16, "cost": 0.0010},
                    },
                )
            else:
                chunks = (
                    {
                        "id": f"explore-simulated-{ordinal}",
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": payload.get("model"),
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"role": "assistant", "content": "COMPLETE"},
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": f"explore-simulated-{ordinal}",
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": payload.get("model"),
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 24, "completion_tokens": 8, "total_tokens": 32, "cost": 0.0011},
                    },
                )
            response = b"".join(_stream(chunk) for chunk in chunks) + b"data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    receiver = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedProvider)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()
    runtime_root = tmp_path.parent / f"{tmp_path.name}-runtime"
    runtime_root.mkdir()
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv(key_env, account_key)
    skill = tmp_path / ".agents" / "skills" / "openspec-explore" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("# Explore\nSummarize the request context.\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Explore E2E"], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "explore-e2e@example.invalid"],
        check=True,
    )
    subprocess.run(["git", "-C", str(tmp_path), "add", ".agents"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "Explore fixture"], check=True)
    projects_cfg = (
        {
            project_id: ProjectConfig(
                repository="simulated/explore",
                opencode=OpenCodeCapabilityConfig(
                    enabled=True,
                    provider=provider,
                    model=model,
                    api_key_env=key_env,
                    roles=["thinking"],
                    timeout_seconds=120,
                ),
            )
        }
        if use_yaml_project
        else {}
    )
    app_config = AppConfig(
        providers={
            provider: ProviderConfig(
                base_url=f"http://127.0.0.1:{receiver.server_port}/v1",
                api_key_env=key_env,
            )
        },
        projects=projects_cfg,
    )
    monkeypatch.setattr("minime.config.load_config", lambda: app_config)
    monkeypatch.setattr("minime.services.agent_runner.load_config", lambda: app_config)
    capacity_adapter = get_provider_adapter(provider, app_config)
    capacity_time = datetime.now(UTC)
    agent_profiles = (
        {}
        if use_yaml_project
        else {
            "thinking": {
                "agent_id": "opencode",
                "model_id": model,
                "provider_id": provider,
                "harness_id": "opencode",
                "route": provider,
                "effort": "medium",
                "workflows": ["$openspec-explore", "$openspec-propose"],
                "skills": ["openspec-explore", "openspec-propose"],
            }
        }
    )
    with Session() as session:
        uow = PostgresPersistenceUnitOfWork(session)
        uow.projects.save(Project(
            project_id=project_id,
            display_name="Simulated Explore E2E",
            repository="simulated/explore",
            agent_profiles=agent_profiles,
        ))
        uow.flush()
        uow.jobs.save(Job(
            job_id=job_id,
            project_id=project_id,
            change_name="issue-718-e2e",
            implementer_role="opencode",
        ))
        uow.pricing_snapshots.save(OpenRouterPricingSnapshot(
            snapshot_id=snapshot_id,
            canonical_model_identity=model,
            routed_model_identity=model,
            prompt_price_per_token=Decimal("0.000001"),
            output_price_per_token=Decimal("0.000002"),
            source="operator_verified",
            provider=provider,
            account_fingerprint=account_fingerprint,
            billing_origin=provider,
        ))
        uow.events.save(Event(
            event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
            project_id=project_id,
            change_id="issue-718-e2e",
            payload={
                "provider": provider,
                "model": model,
                "account_fingerprint": account_fingerprint,
                "state": "AVAILABLE",
                "ordinary_usage_allowed": True,
                "source": capacity_adapter.capacity_source_signal.value,
                "source_invocation_id": f"simulated-capacity-{provider}",
                "quota_scope": f"simulated:{provider}:{model}",
                "available_budget_usd": "100.00",
                "observed_at": capacity_time.isoformat(),
                "expires_at": (capacity_time + timedelta(seconds=45)).isoformat(),
            },
            timestamp=capacity_time,
        ))
        run = OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name="issue-718-e2e",
            base_sha="test-base",
            active_job_id=job_id,
            current_stage=OrchestrationStage.EXPLORING,
        )
        uow.orchestration_runs.save(run)
        uow.commit()
    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: None,
        github_adapter=None,
        worktree_manager=object(),
        agent_runner=CliAgentRunner(),
    )
    reservation_id = None
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            run = uow.orchestration_runs.get_by_id(run_id)
            budget_context, denial = coordinator._resolve_opencode_stage_budget(
                uow, run, role="thinking", stage="EXPLORE"
            )
            assert denial is None and budget_context is not None
            reservation_id = budget_context.budget.reservation_id
            dispatch = coordinator._prepare_native_dispatch(
                uow=uow,
                run=run,
                issue_number=718,
                provider="opencode",
                operation="explore",
                action_type=ExternalActionType.OPENSPEC_EXPLORE_DISPATCH,
                target_identity=f"{run_id}:718:opencode",
                request_fingerprint=f"{provider}:simulated-explore",
                attempt_fields={"workflow_sha256": "simulated-workflow"},
                is_recovery=False,
                recovery_authorization_id=None,
            )
            assert dispatch is not None

            async def explore_work(process_observer):
                return await coordinator._run_explore(
                    worktree_path=tmp_path,
                    provider="opencode",
                    issue_number=718,
                    issue_title="Simulated Explore",
                    issue_body="Describe the simulated change.",
                    project_id=project_id,
                    run_id=run_id,
                    process_start_observer=process_observer,
                    stage_budget=budget_context.budget,
                    stage_eligibility=budget_context.eligibility,
                    provider_base_url=budget_context.provider_base_url,
                    durable_budget_reserver=budget_context.durable_reserver,
                    allow_insecure_local_provider=True,
                )

            result = await coordinator._run_native_dispatch(
                uow=uow,
                run=run,
                operation="explore",
                dispatch=dispatch,
                work=explore_work,
                complete=lambda outcome: (
                    outcome.get("execution") is not None
                    and coordinator._execution_is_successful(outcome["execution"])
                ),
                worktree_path=tmp_path,
            )
            reservation = PostgresBudgetReservationRepository(session).get_by_id(reservation_id)
            assert reservation is not None
            assert reservation.consumed_requests == 2
            assert reservation.max_requests is None
            assert reservation.max_input_tokens is None
            assert reservation.max_output_tokens is None
            assert reservation.consumed_amount_usd > 0
            # Automatic settlement occurred inside _finish_stage_invocation during _run_native_dispatch:
            # verify ledger & budget API BEFORE any manual _settle_stage_cost replay.
            from minime.api.app import get_budget_usage

            budget_payload = get_budget_usage(uow, project_id)
            assert len(budget_payload["ledger"]) == 1
            ledger_row = budget_payload["ledger"][0]
            assert ledger_row["provider"] == provider
            assert ledger_row["canonical_model_identity"] == model
            assert ledger_row["role"] == "thinking"
            assert ledger_row["change_id"] == "issue-718-e2e"
            assert Decimal(str(ledger_row["amount_usd"])) == Decimal("0.002100")
            assert ledger_row["total_tokens"] == 48
            by_model = budget_payload["token_usage_by_model"]
            assert model in by_model
            assert by_model[model]["call_count"] == 1
            assert by_model[model]["amount_usd"] == Decimal("0.002100")
            assert by_model[model]["total_tokens"] == 48

            # Repeating terminal settlement is idempotent and returns the same entry_id.
            replay = coordinator._settle_stage_cost(uow, run, "EXPLORE", result, role="thinking")
            assert replay["status"] == "SETTLED"
            assert replay["entry_id"] == ledger_row["entry_id"]
            uow.commit()
            after_replay = get_budget_usage(uow, project_id)
            assert len(after_replay["ledger"]) == 1
            assert after_replay["token_usage_by_model"][model]["call_count"] == 1
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=2)
        with engine.begin() as connection:
            connection.execute(text("delete from budget_ledger where project_id=:id"), {"id": project_id})
            if reservation_id:
                connection.execute(
                    text("delete from budget_reservations where id=:id"),
                    {"id": reservation_id},
                )
            connection.execute(
                text("delete from orchestration_external_actions where run_id=:id"),
                {"id": run_id},
            )
            connection.execute(
                text("delete from orchestration_stage_events where run_id=:id"),
                {"id": run_id},
            )
            connection.execute(text("delete from events where project_id=:id"), {"id": project_id})
            connection.execute(
                text("delete from orchestration_runs where id=:id"), {"id": run_id}
            )
            connection.execute(
                text("delete from openrouter_pricing_snapshots where id=:id"),
                {"id": snapshot_id},
            )
            connection.execute(text("delete from jobs where id=:id"), {"id": job_id})
            connection.execute(text("delete from projects where id=:id"), {"id": project_id})
        engine.dispose()

    expected_wire_model = model.split("/", 1)[1] if provider == "openrouter" and model.startswith("openrouter/") else model
    assert result["status"] == "READY_TO_PROPOSE", result
    assert received and all(row["gateway"] == "enforced" for row in received)
    assert all(row["model"] == expected_wire_model for row in received)
    assert len(received) == 2


@pytest.mark.asyncio
async def test_real_opencode_explore_recovery_from_exploring_without_job_reaches_ready_to_propose(
    tmp_path: Path, monkeypatch
):
    """Recover a persisted EXPLORING run (active_job_id=None, AMBIGUOUS) through real OpenCode."""
    if sys.platform != "linux" or not shutil.which("opencode") or not shutil.which("bwrap"):
        pytest.skip("requires real OpenCode and Bubblewrap inside isolated Linux")
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("MINIME_TEST_DATABASE_URL must target isolated PostgreSQL")

    from unittest.mock import AsyncMock, MagicMock

    from minime.adapters.provider_adapter import CapacityObservation
    from minime.domain.enums import (
        CapacitySignalSource,
        ExternalOutcome,
        ExternalReasonCode,
        RetrySafety,
    )
    from minime.domain.models import ExternalActionResult, ProjectManagedRepositoryBinding
    from minime.services.worktree_manager import WorktreeInfo, WorktreeManager

    engine = create_engine(database_url, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, prior_attempt_id = (str(uuid4()) for _ in range(3))
    account_key = "simulated-provider-key"
    account_fingerprint = hashlib.sha256(account_key.encode()).hexdigest()
    model = "openrouter/minimax/minimax-m4"
    key_env = "TEST_OPENROUTER_API_KEY"

    received: list[dict] = []

    class SimulatedProvider(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            payload = json.dumps(
                {"data": {"label": "sim", "usage": 0.0, "limit": 10.0, "limit_remaining": 10.0}}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            received.append(
                {
                    "model": payload.get("model"),
                    "gateway": self.headers.get("X-MiniMe-Budget-Gateway"),
                }
            )
            ordinal = len(received)
            has_tool_result = any(
                message.get("role") == "tool" for message in payload.get("messages", [])
            )
            if ordinal == 1 and not has_tool_result:
                chunks = (
                    {
                        "id": "explore-recovery-sim",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": payload.get("model"),
                        "choices": [
                            {"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}
                        ],
                    },
                    {
                        "id": "explore-recovery-sim",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": payload.get("model"),
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "explore-tool",
                                            "type": "function",
                                            "function": {
                                                "name": "bash",
                                                "arguments": json.dumps(
                                                    {"command": "printf 'EXPLORE_RECOVERY_RAN\\n'"}
                                                ),
                                            },
                                        }
                                    ]
                                },
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": "explore-recovery-sim",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": payload.get("model"),
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                    },
                )
            else:
                chunks = (
                    {
                        "id": "explore-recovery-sim",
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": payload.get("model"),
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"role": "assistant", "content": "COMPLETE"},
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": "explore-recovery-sim",
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": payload.get("model"),
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 24, "completion_tokens": 8, "total_tokens": 32},
                    },
                )
            response = b"".join(_stream(chunk) for chunk in chunks) + b"data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    receiver = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedProvider)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()
    runtime_root = tmp_path.parent / f"{tmp_path.name}-runtime-rec"
    runtime_root.mkdir()
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv(key_env, account_key)

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    managed_root = tmp_path / "worktrees"
    managed_root.mkdir()
    skill = repo_dir / ".agents" / "skills" / "openspec-explore" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("# Explore\nSummarize the request context.\n")
    subprocess.run(["git", "init", "-q", str(repo_dir)], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "config", "user.name", "Explore E2E"], check=True)
    subprocess.run(
        ["git", "-C", str(repo_dir), "config", "user.email", "explore-e2e@example.invalid"],
        check=True,
    )
    subprocess.run(["git", "-C", str(repo_dir), "add", ".agents"], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "commit", "-qm", "Explore recovery fixture"], check=True)

    app_config = AppConfig(
        providers={
            "openrouter": ProviderConfig(
                base_url=f"http://127.0.0.1:{receiver.server_port}/v1",
                api_key_env=key_env,
            )
        },
        projects={},
    )
    monkeypatch.setattr("minime.config.load_config", lambda: app_config)
    monkeypatch.setattr("minime.services.agent_runner.load_config", lambda: app_config)
    monkeypatch.setattr("minime.services.provider_health_service.load_config", lambda: app_config)
    monkeypatch.setattr("minime.adapters.provider_adapter.load_config", lambda: app_config)

    async def _simulated_read_only_obs(*args, **kwargs):
        ts = datetime.now(UTC)
        return CapacityObservation(
            provider="openrouter",
            ordinary_usage_allowed=True,
            observed_at=ts,
            expires_at=ts + timedelta(seconds=60),
            source_signal=CapacitySignalSource.PROVIDER_READ_ONLY_CAPACITY,
            account_id=account_fingerprint,
            model=model,
            quota_scope="openrouter_api_key_effective_budget",
            available_budget_usd=Decimal("100.00"),
            prompt_price_per_token=Decimal("0.000001"),
            output_price_per_token=Decimal("0.000002"),
            additional_cost_per_request=Decimal("0"),
            pricing_source="openrouter_catalog_api",
        )

    monkeypatch.setattr(
        "minime.adapters.provider_adapter.OpenRouterProviderAdapter.read_capacity_observation",
        _simulated_read_only_obs,
    )

    capacity_time = datetime.now(UTC)
    github_mock = MagicMock()
    github_mock.list_issues.return_value = ExternalActionResult(
        outcome=ExternalOutcome.SUCCESS,
        source_adapter="github",
        reason_code=ExternalReasonCode.EXECUTION_SUCCESS,
        retry_safety=RetrySafety.SAFE,
        data=[
            {
                "number": 254,
                "title": "Footer SVG",
                "body": "Normalized issue body",
                "labels": [],
                "created_at": "2026-12-18T16:00:00Z",
                "updated_at": "2026-12-18T16:00:00Z",
                "html_url": "https://github.com/Pilopia/multiplo/issues/254",
            }
        ],
    )

    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Explore Recovery E2E",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "model_id": model,
                            "provider_id": "openrouter",
                            "harness_id": "opencode",
                            "route": "openrouter",
                            "effort": "medium",
                            "workflows": ["$openspec-explore", "$openspec-propose"],
                            "skills": ["openspec-explore", "openspec-propose"],
                        }
                    },
                )
            )
            uow.flush()
            uow.project_managed_repository_bindings.save(
                ProjectManagedRepositoryBinding(
                    project_id=project_id,
                    canonical_repository_identity="github.com/pilopia/multiplo",
                    managed_repository_root=str(repo_dir),
                    worktree_parent_dir=str(managed_root),
                )
            )
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity=model,
                    routed_model_identity=model,
                    prompt_price_per_token=Decimal("0.000001"),
                    output_price_per_token=Decimal("0.000002"),
                    source="openrouter_catalog_api",
                    provider="openrouter",
                    account_fingerprint=account_fingerprint,
                    billing_origin="openrouter",
                )
            )
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="request-254-footer-svg",
                    payload={
                        "provider": "openrouter",
                        "model": model,
                        "account_fingerprint": account_fingerprint,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": CapacitySignalSource.PROVIDER_READ_ONLY_CAPACITY.value,
                        "source_invocation_id": "simulated-capacity-openrouter",
                        "quota_scope": "openrouter_api_key_effective_budget",
                        "available_budget_usd": "100.00",
                        "observed_at": capacity_time.isoformat(),
                        "expires_at": (capacity_time + timedelta(seconds=60)).isoformat(),
                    },
                    timestamp=capacity_time,
                )
            )
            uow.orchestration_runs.save(
                OrchestrationRun(
                    run_id=run_id,
                    project_id=project_id,
                    change_name="request-254-footer-svg",
                    base_sha="main",
                    active_job_id=None,
                    current_stage=OrchestrationStage.EXPLORING,
                    resumable_stage=OrchestrationStage.EXPLORING,
                    is_active=True,
                    stop_details={
                        "issue_number": 254,
                        "issue_title": "Footer SVG",
                        "request_normalization": {
                            "normalized": True,
                            "normalized_body": "Normalized issue body",
                        },
                        "explore_attempt": {
                            "attempt_id": prior_attempt_id,
                            "status": "AMBIGUOUS",
                            "provider": "opencode",
                            "issue_number": 254,
                            "action_key": f"explore:{run_id}:{prior_attempt_id}",
                        },
                        "recovery_hold": {
                            "stage": "explore",
                            "reason": "Prior Explore evidence is incomplete.",
                            "attempt_id": prior_attempt_id,
                        },
                    },
                )
            )
            uow.commit()

        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            wt_manager = WorktreeManager(repo_dir, uow=uow)
            wt_manager.create_request_worktree = AsyncMock(
                return_value=WorktreeInfo(
                    path=repo_dir,
                    branch_name="request-254-footer-svg",
                    base_sha="main",
                )
            )
            coordinator = NativeOrchestrationCoordinator(
                uow_factory=lambda: uow,
                github_adapter=github_mock,
                worktree_manager=wt_manager,
                agent_runner=CliAgentRunner(),
            )
            coordinator._run_propose = AsyncMock(
                return_value={"status": "PAUSED", "message": "stop_after_explore"}
            )
            real_run_explore = coordinator._run_explore

            async def _local_run_explore(*args, **kwargs):
                kwargs["allow_insecure_local_provider"] = True
                return await real_run_explore(*args, **kwargs)

            coordinator._run_explore = _local_run_explore

            # 1. Without recovery authorization, must pause without invoking provider or creating Job/reservation.
            unauth = await coordinator.execute_project_request(
                project_id,
                thinker_provider="opencode",
                implementer_provider="opencode",
                reviewer_provider="deepseek",
            )
            assert unauth.status == "PAUSED"
            assert len(received) == 0
            assert len(uow.jobs.list_by_project(project_id)) == 0
            assert (
                uow.budget_reservations.get_by_idempotency_key(
                    f"opencode-stage:{run_id}:EXPLORE:thinking"
                )
                is None
            )

            # 2. Authorize Explore recovery via supported mechanism and dispatch real OpenCode.
            recovery_auth_id = str(uuid4())
            accepted = coordinator.register_recovery_authorization(
                project_id=project_id,
                run_id=run_id,
                authorization_reference=recovery_auth_id,
                actor_identity="operator@example.com",
                source_interface="api",
                issue_number=254,
                provider="opencode",
                prior_attempt_id=prior_attempt_id,
                stage="explore",
            )
            assert accepted is True

            resumed = await coordinator.execute_project_request(
                project_id,
                explore_recovery_authorization_id=recovery_auth_id,
                thinker_provider="opencode",
                implementer_provider="opencode",
                reviewer_provider="deepseek",
            )
            persisted_run = uow.orchestration_runs.get_by_id(run_id)
            assert persisted_run is not None
            assert persisted_run.active_job_id is not None
            assert persisted_run.current_stage == OrchestrationStage.PROPOSING, (
                f"resumed={resumed}, received={received}"
            )
            assert (persisted_run.stop_details or {}).get("explore_attempt", {}).get(
                "status"
            ) == "COMPLETE"
            assert len(uow.jobs.list_by_project(project_id)) == 1
            reservation = uow.budget_reservations.get_by_idempotency_key(
                f"opencode-stage:{run_id}:EXPLORE:thinking"
            )
            assert reservation is not None
            assert reservation.job_id == persisted_run.active_job_id
            assert received and all(row["gateway"] == "enforced" for row in received)
            assert all(row["model"] == "minimax/minimax-m4" for row in received)
            provider_calls_after_ready = len(received)

            # 3. Repeating without a new authorization must not re-invoke the provider or duplicate Job/reservation.
            repeat_res = await coordinator.execute_project_request(
                project_id,
                thinker_provider="opencode",
                implementer_provider="opencode",
                reviewer_provider="deepseek",
            )
            assert repeat_res is not None
            assert len(received) == provider_calls_after_ready
            assert len(uow.jobs.list_by_project(project_id)) == 1
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=2)
        with engine.begin() as connection:
            connection.execute(
                text("delete from budget_reservations where project_id=:id"), {"id": project_id}
            )
            connection.execute(
                text("delete from operator_action_records where project_id=:id"),
                {"id": project_id},
            )
            connection.execute(
                text("delete from orchestration_external_actions where run_id=:id"),
                {"id": run_id},
            )
            connection.execute(
                text("delete from orchestration_stage_events where run_id=:id"),
                {"id": run_id},
            )
            connection.execute(text("delete from events where project_id=:id"), {"id": project_id})
            connection.execute(
                text("delete from orchestration_runs where id=:id"), {"id": run_id}
            )
            connection.execute(
                text("delete from openrouter_pricing_snapshots where id=:id"),
                {"id": snapshot_id},
            )
            connection.execute(text("delete from jobs where project_id=:id"), {"id": project_id})
            connection.execute(
                text("delete from project_managed_repository_bindings where project_id=:id"),
                {"id": project_id},
            )
            connection.execute(text("delete from projects where id=:id"), {"id": project_id})
        engine.dispose()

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

        def do_GET(self):
            payload = json.dumps(
                {"data": {"label": "sim", "usage": 0.0, "limit": 10.0, "limit_remaining": 10.0}}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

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


@pytest.mark.asyncio
async def test_real_opencode_apply_completes_small_change_above_pilot_amount_without_operator_caps(
    tmp_path: Path, monkeypatch
):
    """A real OpenCode CLI completes native Apply through a local-only provider simulator."""
    if sys.platform != "linux" or not shutil.which("opencode") or not shutil.which("bwrap"):
        pytest.skip("requires real OpenCode and Bubblewrap inside isolated Linux")

    received: list[dict] = []
    lock = threading.Lock()
    change_file = "small-apply-result.txt"

    class SimulatedProvider(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            payload = json.dumps(
                {"data": {"label": "sim", "usage": 0.0, "limit": 10.0, "limit_remaining": 10.0}}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            with lock:
                ordinal = len(received) + 1
                received.append({
                    "ordinal": ordinal,
                    "route": "budget-gateway" if self.headers.get("X-MiniMe-Budget-Gateway") else "direct-bypass",
                    "model": payload.get("model"),
                    "message_roles": [message.get("role") for message in payload.get("messages", [])],
                    "tools": [tool.get("function", {}).get("name") for tool in payload.get("tools", [])],
                    "last_message": payload.get("messages", [])[-1] if payload.get("messages") else None,
                })
            tools = payload.get("tools", [])
            tool_result_present = any(message.get("role") == "tool" for message in payload.get("messages", []))
            if not tools:
                chunks = ({
                    "id": "chatcmpl-apply-title", "object": "chat.completion.chunk", "created": ordinal,
                    "model": "vendor/test-model",
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Apply candidate"}, "finish_reason": None}],
                }, {
                    "id": "chatcmpl-apply-title", "object": "chat.completion.chunk", "created": ordinal,
                    "model": "vendor/test-model",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24},
                })
            elif tool_result_present:
                chunks = ({
                    "id": f"chatcmpl-apply-{ordinal}", "object": "chat.completion.chunk", "created": ordinal,
                    "model": "vendor/test-model", "choices": [{"index": 0, "delta": {"role": "assistant", "content": "COMPLETE"}, "finish_reason": None}],
                }, {
                    "id": f"chatcmpl-apply-{ordinal}", "object": "chat.completion.chunk", "created": ordinal,
                    "model": "vendor/test-model", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24},
                })
            else:
                command = (
                    "openspec status --change issue-718-simulated-apply --json >/dev/null && "
                    "openspec instructions apply --change issue-718-simulated-apply --json >/dev/null && "
                    f"printf 'applied through OpenCode\\n' > {change_file} && "
                    "sed -i 's/- \\[ \\]/- [x]/' openspec/changes/issue-718-simulated-apply/tasks.md && "
                    "printf 'SMALL_APPLY_CHANGED\\n'"
                )
                chunks = (
                    {"id": "chatcmpl-apply-1", "object": "chat.completion.chunk", "created": 1,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]},
                    {"id": "chatcmpl-apply-1", "object": "chat.completion.chunk", "created": 1,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {"tool_calls": [{
                         "index": 0, "id": "small-apply-write", "type": "function",
                         "function": {"name": "bash", "arguments": json.dumps({"command": command})},
                     }]}, "finish_reason": None}]},
                    {"id": "chatcmpl-apply-1", "object": "chat.completion.chunk", "created": 1,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                )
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
    runtime_root.mkdir()
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv("TEST_OPENROUTER_API_KEY", "simulated-only-account-key")

    skill_source = Path(__file__).resolve().parents[1] / ".agents" / "skills" / "openspec-apply-change" / "SKILL.md"
    skill = tmp_path / ".agents" / "skills" / "openspec-apply-change" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    shutil.copyfile(skill_source, skill)
    change_dir = tmp_path / "openspec" / "changes" / "issue-718-simulated-apply"
    change_dir.mkdir(parents=True)
    (tmp_path / "openspec" / "config.yaml").write_text("schema: spec-driven\n")
    (change_dir / "proposal.md").write_text("# Small isolated Apply change\n")
    (change_dir / "design.md").write_text("# Small isolated Apply design\n")
    (change_dir / "specs").mkdir()
    (change_dir / "specs" / "small-change.md").write_text("## ADDED Requirements\n\n### Requirement: Small change\nThe file is applied.\n")
    (change_dir / "tasks.md").write_text("## Tasks\n\n- [ ] 1.1 Create small-apply-result.txt with the Apply result.\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "isolated Apply candidate"], check=True)
    sha = subprocess.check_output(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], text=True).strip()

    budget = OpenCodeStageBudget(
        reservation_id="issue-718-provider-budget-smoke",
        canonical_model="vendor/test-model",
        max_requests=None,
        max_input_tokens=None,
        max_output_tokens=None,
        max_cost_usd=Decimal("1.00"),
        prompt_price_per_token=Decimal("0.000001"),
        output_price_per_token=Decimal("0.000002"),
        wire_model="test-model",
    )
    ledger = {"requests": 0, "input": 0, "output": 0, "cost": Decimal("0")}

    def reserve_stage_request(*, input_tokens, output_tokens, amount_usd):
        next_cost = ledger["cost"] + amount_usd
        if next_cost > budget.max_cost_usd:
            return False, "USD_LIMIT_EXCEEDED", None, ledger["input"], ledger["output"], ledger["cost"]
        ledger.update(
            requests=ledger["requests"] + 1,
            input=ledger["input"] + input_tokens,
            output=ledger["output"] + output_tokens,
            cost=next_cost,
        )
        return True, "RESERVED_BEFORE_SEND", ledger["requests"], ledger["input"], ledger["output"], ledger["cost"]

    identity = StageExecutionIdentity(
        role="execution", harness="opencode", billing_provider="openrouter",
        billing_account="simulated-account", canonical_model=budget.canonical_model,
        quota_scope="simulated-account:test-model",
    )
    eligibility = StageEligibilityResult(
        eligible=True, reason=None, identity=identity,
        capacity_observed_at=datetime.now(UTC), budget_reservation_id=budget.reservation_id,
    )
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True, provider="openrouter", model="vendor/test-model",
            api_key_env="TEST_OPENROUTER_API_KEY", roles=["execution"], timeout_seconds=120,
        ),
        project_id="mini-me-e2e", managed_worktree_path=tmp_path,
    )
    request = OpenCodeRequest(
        project_id="mini-me-e2e", role="execution", operation="apply",
        worktree_path=tmp_path, candidate_sha=sha,
        prompt=("Use the official native OpenSpec Apply workflow for issue-718-simulated-apply. "
                "Complete task 1.1 by creating small-apply-result.txt in this candidate and return COMPLETE."),
        run_id="issue-718-provider-budget-smoke", stage_budget=budget,
        stage_eligibility=eligibility,
        provider_base_url=f"http://127.0.0.1:{receiver.server_port}/v1",
        allow_insecure_local_provider=True,
        durable_budget_reserver=reserve_stage_request,
    )
    try:
        outcome = await adapter.dispatch(request)
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=2)

    print("provider receiver:", received)
    print("Apply evidence:", outcome.evidence)
    print("fixture files:", sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_file()))
    assert outcome.accepted, outcome.evidence.failure_reason
    assert outcome.evidence.exit_code == 0
    assert (tmp_path / change_file).read_text() == "applied through OpenCode\n"
    assert "- [x] 1.1" in (change_dir / "tasks.md").read_text()
    assert [row["route"] for row in received] == ["budget-gateway"] * len(received)
    assert len(received) >= 2
    assert ledger["cost"] > Decimal("0.10")
    assert ledger["cost"] < budget.max_cost_usd
    assert budget.max_requests is None and budget.max_input_tokens is None and budget.max_output_tokens is None


def _STAGE_GATE(reservation_id: str):
    from minime.services.opencode_adapter import _STAGE_BUDGET_GATES

    return _STAGE_BUDGET_GATES[reservation_id]


@pytest.mark.asyncio
async def test_orchestrated_opencode_apply_uses_one_postgres_budget_and_closes_claim(
    tmp_path: Path, monkeypatch
):
    """Exercise the coordinator Apply invocation through real OpenCode and PostgreSQL."""
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("MINIME_TEST_DATABASE_URL must target isolated PostgreSQL")
    if sys.platform != "linux" or not shutil.which("opencode") or not shutil.which("bwrap"):
        pytest.skip("requires real OpenCode and Bubblewrap inside isolated Linux")

    engine = create_engine(database_url, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id, job_id, snapshot_id, run_id = (str(uuid4()) for _ in range(4))
    api_key = "simulated-openrouter-account-key"
    account = __import__("hashlib").sha256(api_key.encode()).hexdigest()
    provider_port: int | None = None
    received: list[dict] = []
    receiver: ThreadingHTTPServer | None = None
    thread: threading.Thread | None = None
    reservation_id: str | None = None
    worktree = tmp_path / "candidate"

    class RecordingCliAgentRunner(CliAgentRunner):
        def __init__(self):
            super().__init__()
            self.results = []

        async def run(self, *args, **kwargs):
            result = await super().run(*args, **kwargs)
            self.results.append(result)
            return result

    class SimulatedProvider(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            payload = json.dumps(
                {"data": {"label": "sim", "usage": 0.0, "limit": 10.0, "limit_remaining": 10.0}}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            ordinal = len(received) + 1
            messages = payload.get("messages", [])
            message_trace = [
                {
                    "role": message.get("role"),
                    "tool_call_id": message.get("tool_call_id"),
                    "content_summary": (
                        str(message.get("content") or "")
                        .replace(str(worktree), "<authorized-worktree>")
                        if "TOOL_VISIBLE_INSIDE" in str(message.get("content") or "")
                        else f"sha256:{__import__('hashlib').sha256(str(message.get('content') or '').encode()).hexdigest()}"
                    ),
                }
                for message in messages
            ]
            received.append({
                "ordinal": ordinal,
                "route": "budget-gateway" if self.headers.get("X-MiniMe-Budget-Gateway") else "direct-bypass",
                "model": payload.get("model"),
                "messages": message_trace,
            })
            if ordinal == 2:
                result_file = worktree / "legitimate-tool-result.txt"
                command = (
                    f"pwd; touch {result_file}; "
                    f"test -f {result_file} && printf 'TOOL_VISIBLE_INSIDE\\n'"
                )
                chunks = (
                    {"id": "chatcmpl-2", "object": "chat.completion.chunk", "created": 2,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]},
                    {"id": "chatcmpl-2", "object": "chat.completion.chunk", "created": 2,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {"tool_calls": [{
                         "index": 0, "id": "issue718-tool-1", "type": "function",
                         "function": {"name": "bash", "arguments": json.dumps({"command": command})},
                     }]}, "finish_reason": None}]},
                    {"id": "chatcmpl-2", "object": "chat.completion.chunk", "created": 2,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                )
            elif ordinal == 1:
                chunks = (
                    {"id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Apply simulation"}, "finish_reason": None}]},
                    {"id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}},
                )
            else:
                chunks = (
                    {"id": f"chatcmpl-{ordinal}", "object": "chat.completion.chunk", "created": ordinal,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Tool result acknowledged; Apply simulation complete."}, "finish_reason": None}]},
                    {"id": f"chatcmpl-{ordinal}", "object": "chat.completion.chunk", "created": ordinal,
                     "model": "vendor/test-model", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28}},
                )
            body = b"".join(_stream(item) for item in chunks) + b"data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    try:
        with engine.connect() as connection:
            assert connection.execute(text("select current_database()")).scalar_one() == "minime_test"

        receiver = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedProvider)
        provider_port = receiver.server_port
        thread = threading.Thread(target=receiver.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(tmp_path / "runtime"))
        (tmp_path / "runtime").mkdir()
        monkeypatch.setenv("TEST_OPENROUTER_API_KEY", api_key)

        skill = worktree / ".agents" / "skills" / "openspec-apply-change"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# Apply\nUse native OpenSpec Apply.\n")
        change_dir = worktree / "openspec" / "changes" / "issue-718-e2e"
        change_dir.mkdir(parents=True)
        (change_dir / "tasks.md").write_text("# Tasks\n")
        subprocess.run(["git", "init", "-q", str(worktree)], check=True)
        subprocess.run(["git", "-C", str(worktree), "config", "user.name", "Test"], check=True)
        subprocess.run(["git", "-C", str(worktree), "config", "user.email", "test@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(worktree), "add", "."], check=True)
        subprocess.run(["git", "-C", str(worktree), "commit", "-qm", "candidate"], check=True)

        app_config = AppConfig(
            openrouter=OpenRouterConfig(base_url=f"http://127.0.0.1:{provider_port}/v1"),
            projects={project_id: ProjectConfig(
                repository="test/repo",
                implementer="opencode",
                opencode=OpenCodeCapabilityConfig(
                    enabled=True,
                    provider="openrouter",
                    model="vendor/test-model",
                    api_key_env="TEST_OPENROUTER_API_KEY",
                    roles=["execution"],
                    timeout_seconds=120,
                    stage_max_cost_usd=Decimal("0.16"),
                    stage_max_requests=10,
                    stage_max_input_tokens=80_000,
                    stage_max_output_tokens=100_000,
                ),
            )},
        )
        monkeypatch.setattr("minime.config.load_config", lambda: app_config)
        monkeypatch.setattr("minime.services.agent_runner.load_config", lambda: app_config)

        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(Project(
                project_id=project_id, display_name="OpenCode orchestration E2E", repository="test/repo"
            ))
            uow.flush()
            uow.jobs.save(Job(
                job_id=job_id, project_id=project_id, change_name="issue-718-e2e", implementer_role="opencode"
            ))
            uow.pricing_snapshots.save(OpenRouterPricingSnapshot(
                snapshot_id=snapshot_id,
                canonical_model_identity="vendor/test-model",
                routed_model_identity="vendor/test-model",
                # The receiver is simulated; this explicit synthetic tariff lets
                # title + tool + tool-result requests fit below the fixed $0.16 cap.
                prompt_price_per_token=Decimal("0.0000005"),
                output_price_per_token=Decimal("0.000001"),
                source="operator_verified",
                provider="openrouter",
                account_fingerprint=account,
                billing_origin="openrouter",
            ))
            capacity_time = datetime.now(UTC)
            uow.events.save(Event(
                event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                project_id=project_id,
                change_id="issue-718-e2e",
                payload={
                    "provider": "openrouter", "model": "vendor/test-model",
                    "account_fingerprint": account, "state": "AVAILABLE",
                    "ordinary_usage_allowed": True, "source": "provider_read_only_capacity",
                    "source_invocation_id": "simulated-capacity-source",
                    "quota_scope": "simulated-account:vendor/test-model",
                    "available_budget_usd": "0.16",
                    "observed_at": capacity_time.isoformat(),
                    "expires_at": (capacity_time + timedelta(seconds=45)).isoformat(),
                }, timestamp=capacity_time,
            ))
            run = OrchestrationRun(
                run_id=run_id, project_id=project_id, change_name="issue-718-e2e",
                base_sha="test-base", active_job_id=job_id,
                current_stage=OrchestrationStage.IMPLEMENTING,
            )
            uow.orchestration_runs.save(run)
            uow.commit()

            agent_runner = RecordingCliAgentRunner()
            coordinator = NativeOrchestrationCoordinator(
                uow_factory=lambda: uow,
                github_adapter=None,
                worktree_manager=object(),
                agent_runner=agent_runner,
            )
            invocation = await coordinator._begin_stage_invocation(
                uow, run, worktree, "APPLY", execution_role="execution"
            )
            assert invocation is not None
            budget_context, denial = coordinator._resolve_opencode_apply_budget(uow, run)
            assert denial is None and budget_context is not None
            reservation_id = budget_context.budget.reservation_id
            initial_outcome = await coordinator._run_claimed(
                uow,
                invocation.claim,
                lambda: coordinator._run_apply(
                    worktree,
                    "opencode",
                    "issue-718-e2e",
                    project_id=project_id,
                    run_id=run_id,
                    stage_budget=budget_context.budget,
                    stage_eligibility=budget_context.eligibility,
                    provider_base_url=budget_context.provider_base_url,
                    durable_budget_reserver=budget_context.durable_reserver,
                    allow_insecure_local_provider=True,
                ),
            )
            tool_result_messages = (
                [message for message in received[2]["messages"] if message["role"] == "tool"]
                if len(received) > 2 else []
            )
            print(
                "tool trace:",
                {
                    "simulated_title_response": {"request_ordinal": 1, "content": "Apply simulation"},
                    "simulated_tool_response": {
                        "request_ordinal": 2,
                        "tool_call_id": "issue718-tool-1",
                        "tool_name": "bash",
                        "command": "pwd; touch <authorized-worktree>/legitimate-tool-result.txt; test -f ...",
                    },
                    "tool_execution_trace": [
                        line.replace(str(worktree), "<authorized-worktree>")
                        for line in agent_runner.results[-1].stderr[-4:]
                    ],
                    "tool_stdout": [
                        line.replace(str(worktree), "<authorized-worktree>")
                        for line in agent_runner.results[-1].stdout
                    ],
                    "tool_call_response_request": received[1],
                    "tool_result_request": received[2]["messages"] if len(received) > 2 else None,
                    "correlated_tool_result": next(
                        (message for message in tool_result_messages
                         if message.get("tool_call_id") == "issue718-tool-1"), None
                    ),
                    "outside_worktree_file_visible": (worktree / "legitimate-tool-result.txt").is_file(),
                    "first_attempt_error": (initial_outcome.error or "").replace(
                        str(worktree), "<authorized-worktree>"
                    ),
                    "opencode_stdout": agent_runner.results[-1].stdout,
                    "opencode_stderr": [
                        line.replace(str(worktree), "<authorized-worktree>")
                        for line in agent_runner.results[-1].stderr
                    ],
                },
            )
            assert (worktree / "legitimate-tool-result.txt").is_file(), (
                (initial_outcome.error or "").replace(str(worktree), "<authorized-worktree>")
            )
            assert any(
                message["tool_call_id"] == "issue718-tool-1"
                and "TOOL_VISIBLE_INSIDE" in message["content_summary"]
                for message in tool_result_messages
            )

            # A new OpenCode process and a reconstructed gateway must reload the same
            # reservation's consumed budget from PostgreSQL before retrying.
            from minime.services.opencode_adapter import _STAGE_BUDGET_GATES

            _STAGE_BUDGET_GATES.pop(reservation_id, None)
            retry_outcome = await coordinator._run_claimed(
                uow,
                invocation.claim,
                lambda: coordinator._run_apply(
                    worktree,
                    "opencode",
                    "issue-718-e2e",
                    project_id=project_id,
                    run_id=run_id,
                    recovery_context="Retry the same authorized stage after a simulated process restart.",
                    stage_budget=budget_context.budget,
                    stage_eligibility=budget_context.eligibility,
                    provider_base_url=budget_context.provider_base_url,
                    durable_budget_reserver=budget_context.durable_reserver,
                    allow_insecure_local_provider=True,
                ),
            )
            outcome = retry_outcome
            print(
                "restart retry trace:",
                {"new_gateway_instance": _STAGE_BUDGET_GATES[reservation_id] is not None,
                 "retry_status": retry_outcome.status, "retry_error": retry_outcome.error},
            )
            await coordinator._finish_stage_invocation(
                uow,
                run,
                invocation,
                outcome.status,
                {"candidate_sha": outcome.candidate_sha, "error": outcome.error},
            )
            assert outcome.status == "FAILED"
            assert not uow.claims.validate_cas(
                invocation.claim.claim_key,
                invocation.claim.owner_instance_id,
                invocation.claim.fence_token,
            )
            attempt_events = [
                event for event in uow.orchestration_stage_events.list_by_run(run_id)
                if (event.evidence_references or {}).get("attempt_id") == invocation.attempt_id
            ]
            assert sum(event.event_type == "STAGE_INVOCATION_STARTED" for event in attempt_events) == 1
            assert sum(event.event_type == "STAGE_INVOCATION_FAILED" for event in attempt_events) == 1

        print("orchestrator provider receiver:", received)
        with Session() as session:
            reservation = PostgresBudgetReservationRepository(session).get_by_id(reservation_id)
            assert reservation is not None
            assert session.execute(
                text("select count(*) from budget_reservations where project_id=:project and run_id=:run"),
                {"project": project_id, "run": run_id},
            ).scalar_one() == 1
            print(
                "durable reservation after reconstructed gateway retry:",
                {"requests": reservation.consumed_requests,
                 "input_tokens": reservation.consumed_input_tokens,
                 "output_tokens": reservation.consumed_output_tokens,
                 "amount_usd": str(reservation.consumed_amount_usd)},
            )
            assert reservation.consumed_requests == 3
            assert reservation.consumed_input_tokens > 0
            assert reservation.consumed_output_tokens > 0
            assert reservation.consumed_amount_usd > 0
            assert reservation.consumed_amount_usd < Decimal("0.16")
        assert len(received) == 3
        assert all(row["route"] == "budget-gateway" for row in received)
        assert all(row["model"] == "vendor/test-model" for row in received)
        retry_gate = _STAGE_BUDGET_GATES[reservation_id]
        assert retry_gate.request_log[-1].decision == "BLOCK"
        assert retry_gate.request_log[-1].reason == "OUTPUT_TOKEN_LIMIT_EXCEEDED"
        assert retry_gate.request_log[-1].input_token_upper_bound == reservation.consumed_input_tokens
        assert retry_gate.request_log[-1].output_token_bound == reservation.consumed_output_tokens
        assert Decimal(retry_gate.request_log[-1].reserved_cost_usd) == reservation.consumed_amount_usd
    finally:
        if receiver is not None:
            receiver.shutdown()
            receiver.server_close()
        if thread is not None:
            thread.join(timeout=2)
        with engine.begin() as connection:
            if reservation_id:
                connection.execute(text("delete from budget_reservations where id=:id"), {"id": reservation_id})
            connection.execute(text("delete from orchestration_stage_events where run_id=:id"), {"id": run_id})
            connection.execute(text("delete from events where project_id=:id"), {"id": project_id})
            connection.execute(text("delete from orchestration_runs where id=:id"), {"id": run_id})
            connection.execute(text("delete from openrouter_pricing_snapshots where id=:id"), {"id": snapshot_id})
            connection.execute(text("delete from jobs where id=:id"), {"id": job_id})
            connection.execute(text("delete from projects where id=:id"), {"id": project_id})
        engine.dispose()


@pytest.mark.parametrize(
    "reported_budget,expected_reason",
    [
        (None, "OPENCODE_PROVIDER_REPORTED_BUDGET_UNAVAILABLE"),
        ("0.09", "OPENCODE_PROVIDER_REPORTED_BUDGET_BELOW_STAGE_LIMIT"),
    ],
)
def test_opencode_stage_budget_requires_provider_budget_to_cover_stage_cap(
    reported_budget, expected_reason
):
    import hashlib
    from types import SimpleNamespace

    now = datetime.now(UTC)
    key = "billing-key"
    payload = {
        "provider": "openrouter",
        "model": "mistralai/mistral-nemo",
        "account_fingerprint": hashlib.sha256(key.encode()).hexdigest(),
        "source_invocation_id": "capacity-read-1",
        "quota_scope": "openrouter_api_key_effective_budget",
        "observed_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=60)).isoformat(),
        "source": "provider_read_only_capacity",
        "ordinary_usage_allowed": True,
        "available_budget_usd": reported_budget,
        "state": "AVAILABLE",
    }

    class Events:
        def list_events(self, **kwargs):
            del kwargs
            return [Event(event_type=EventType.PROVIDER_CAPACITY_OBSERVED, payload=payload)]

    capability = SimpleNamespace(
        provider="openrouter",
        model="mistralai/mistral-nemo",
        api_key_env="OPENROUTER_API_KEY",
        stage_max_cost_usd="0.10",
        stage_max_requests=2,
        stage_max_input_tokens=1000,
        stage_max_output_tokens=1000,
    )
    run = SimpleNamespace(project_id="project", run_id="run")
    result, reason = prepare_authorized_opencode_stage_budget(
        uow=SimpleNamespace(events=Events()),
        run=run,
        capability=capability,
        role="execution",
        billing_account_key=key,
        provider_base_url="https://openrouter.ai/api/v1",
        stage="APPLY",
    )
    assert result is None
    assert reason == expected_reason


@pytest.mark.asyncio
async def test_normal_coordinator_verify_uses_budget_gateway_and_settles(tmp_path: Path, monkeypatch):
    """Run coordinator's native _run_verify through real OpenCode + gateway + automatic settlement."""
    if sys.platform != "linux" or not shutil.which("opencode") or not shutil.which("bwrap"):
        pytest.skip("requires real OpenCode and Bubblewrap inside isolated Linux")
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("MINIME_TEST_DATABASE_URL must target isolated PostgreSQL")

    from minime.api.app import get_budget_usage
    from minime.services.orchestration_coordinator import RecoveryClaimContext, StageInvocation

    engine = create_engine(database_url, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id, job_id, snapshot_id, run_id = (str(uuid4()) for _ in range(4))
    account_key = "simulated-verify-key"
    account_fingerprint = hashlib.sha256(account_key.encode()).hexdigest()

    class SimulatedVerifyProvider(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            chunks = (
                {
                    "id": "verify-simulated-1",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": payload.get("model"),
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "role": "assistant",
                                "content": '{"verdict":"READY_TO_MERGE","summary":"ok","findings":[]}',
                            },
                            "finish_reason": None,
                        }
                    ],
                },
                {
                    "id": "verify-simulated-1",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": payload.get("model"),
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50, "cost": 0.0015},
                },
            )
            body = b"".join(
                f"data: {json.dumps(c)}\n\n".encode("utf-8") for c in chunks
            ) + b"data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    receiver = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedVerifyProvider)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("TEST_OPENROUTER_API_KEY", account_key)
    app_config = AppConfig(
        providers={
            "openrouter": ProviderConfig(
                base_url=f"http://127.0.0.1:{receiver.server_port}/v1",
                api_key_env="TEST_OPENROUTER_API_KEY",
            )
        }
    )
    monkeypatch.setattr("minime.config.load_config", lambda: app_config)
    monkeypatch.setattr("minime.services.agent_runner.load_config", lambda: app_config)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=tmp_path, check=True)
    (tmp_path / "README.md").write_text("verify\n")
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-verify-change"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# OpenSpec Verify\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp_path, check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()

    capacity_adapter = get_provider_adapter("openrouter", app_config)
    now = datetime.now(UTC)
    model = "openrouter/minimax/minimax-m4"
    reservation_id = None
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Simulated Verify E2E",
                    repository="simulated/verify",
                    agent_profiles={
                        "execution": {
                            "agent_id": "opencode",
                            "model_id": model,
                            "provider_id": "openrouter",
                            "harness_id": "opencode",
                            "route": "openrouter",
                            "workflows": ["$openspec-verify"],
                            "skills": ["openspec-verify"],
                        }
                    },
                )
            )
            uow.flush()
            uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name="issue-718-verify-e2e",
                    implementer_role="execution",
                )
            )
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity=model,
                    routed_model_identity=model,
                    prompt_price_per_token=Decimal("0.000001"),
                    output_price_per_token=Decimal("0.000002"),
                    source="operator_verified",
                    provider="openrouter",
                    account_fingerprint=account_fingerprint,
                    billing_origin="openrouter",
                )
            )
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="issue-718-verify-e2e",
                    payload={
                        "provider": "openrouter",
                        "model": model,
                        "account_fingerprint": account_fingerprint,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": capacity_adapter.capacity_source_signal.value,
                        "source_invocation_id": "simulated-cap-verify",
                        "quota_scope": f"simulated:openrouter:{model}",
                        "available_budget_usd": "100.00",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=45)).isoformat(),
                    },
                    timestamp=now,
                )
            )
            uow.orchestration_runs.save(
                OrchestrationRun(
                    run_id=run_id,
                    project_id=project_id,
                    change_name="issue-718-verify-e2e",
                    base_sha=sha,
                    active_job_id=job_id,
                    current_stage=OrchestrationStage.VERIFYING,
                )
            )
            uow.commit()

            coordinator = NativeOrchestrationCoordinator(
                uow_factory=lambda: PostgresPersistenceUnitOfWork(Session()),
                github_adapter=object(),
                worktree_manager=object(),
                agent_runner=CliAgentRunner(),
            )
            run = uow.orchestration_runs.get_by_id(run_id)
            run, verify_ctx, verify_err = await coordinator._prepare_opencode_stage_budget_context(
                uow, run, provider="opencode", role="execution", stage="VERIFY"
            )
            assert verify_err is None and verify_ctx is not None
            reservation_id = verify_ctx.budget.reservation_id
            acquired = uow.claims.acquire_or_reacquire(
                claim_key=f"stage-invocation:{run_id}:VERIFY:{sha}",
                owner_instance_id="e2e-verify",
                lease_seconds=60,
            )
            claim = RecoveryClaimContext(
                claim_key=acquired.claim_key,
                owner_instance_id=acquired.owner_instance_id,
                fence_token=acquired.fence_token,
                lease_expires_at=acquired.lease_expires_at,
            )
            invocation = StageInvocation(
                attempt_id=f"att-ver-{uuid4().hex[:6]}",
                claim=claim,
                claim_key=claim.claim_key,
                candidate={"sha": sha},
                recovery_count=0,
                started_monotonic=0.0,
            )
            coordinator._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_STARTED",
                {"attempt_id": invocation.attempt_id, "execution_role": "execution"},
                commit=True,
            )
            verify_outcome = await coordinator._run_verify(
                tmp_path,
                "opencode",
                "issue-718-verify-e2e",
                project_id=project_id,
                candidate_sha=sha,
                attempt_id=invocation.attempt_id,
                run_id=run_id,
                stage_budget=verify_ctx.budget,
                stage_eligibility=verify_ctx.eligibility,
                provider_base_url=verify_ctx.provider_base_url,
                durable_budget_reserver=verify_ctx.durable_reserver,
                allow_insecure_local_provider=True,
            )
            assert verify_outcome.status == "COMPLETE"
            await coordinator._finish_stage_invocation(
                uow,
                run,
                invocation,
                verify_outcome.status,
                {"summary": verify_outcome.summary, "cost_evidence": verify_outcome.cost_evidence},
            )
            budget_payload = get_budget_usage(uow, project_id)
            assert len(budget_payload["ledger"]) == 1
            row = budget_payload["ledger"][0]
            assert row["role"] == "execution"
            assert row["canonical_model_identity"] == model
            assert Decimal(str(row["amount_usd"])) == Decimal("0.001500")
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=2)
        with engine.begin() as conn:
            conn.execute(text("delete from budget_ledger where project_id=:id"), {"id": project_id})
            if reservation_id:
                conn.execute(text("delete from budget_reservations where id=:id"), {"id": reservation_id})
            conn.execute(text("delete from orchestration_stage_events where run_id=:id"), {"id": run_id})
            conn.execute(text("delete from events where project_id=:id"), {"id": project_id})
            conn.execute(text("delete from orchestration_runs where id=:id"), {"id": run_id})
            conn.execute(text("delete from jobs where project_id=:id"), {"id": project_id})
            conn.execute(text("delete from openrouter_pricing_snapshots where id=:id"), {"id": snapshot_id})
            conn.execute(text("delete from projects where id=:id"), {"id": project_id})
        engine.dispose()


@pytest.mark.asyncio
async def test_real_opencode_validating_to_pr1_and_ui_cost_reconciliation(
    tmp_path: Path, monkeypatch
):
    """Real OpenCode + Postgres: VALIDATING -> APPLY -> VERIFY -> PR1, SVG candidate, ledger/API/UI chart reconciliation."""
    if sys.platform != "linux" or not shutil.which("opencode") or not shutil.which("bwrap"):
        pytest.skip("requires real OpenCode and Bubblewrap inside isolated Linux")
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("MINIME_TEST_DATABASE_URL must target isolated PostgreSQL")

    from typing import Any
    from unittest.mock import AsyncMock, MagicMock

    from fastapi.testclient import TestClient

    from minime.api.app import app, get_budget_usage, get_current_operator, get_uow
    from minime.domain.enums import ExternalOutcome, OrchestrationStage
    from minime.domain.models import (
        AuthorizedOperator,
        ExternalActionResult,
        ProjectManagedRepositoryBinding,
    )
    from minime.services.worktree_manager import WorktreeInfo, WorktreeManager

    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    worktree = tmp_path / "wt"
    subprocess.run(["git", "clone", "-q", str(bare), str(worktree)], check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=worktree, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=worktree, check=True)
    (worktree / ".git" / "info" / "exclude").write_text(
        ".minime/\n.pytest_cache/\n__pycache__/\n*.pyc\n", encoding="utf-8"
    )

    repo_root = Path(__file__).resolve().parents[1]
    for skill_name in (
        "openspec-propose",
        "openspec-apply-change",
        "openspec-verify-change",
        "minime-pr-preparer",
    ):
        src_skill = repo_root / ".agents" / "skills" / skill_name / "SKILL.md"
        if not src_skill.is_file():
            src_skill = repo_root / ".agent" / "skills" / skill_name / "SKILL.md"
        dst_skill = worktree / ".agents" / "skills" / skill_name / "SKILL.md"
        dst_skill.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_skill, dst_skill)
    (worktree / "openspec" / "config.yaml").parent.mkdir(parents=True, exist_ok=True)
    (worktree / "openspec" / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")

    change_name = "req-254-footer-svg"
    change_dir = worktree / "openspec" / "changes" / change_name
    (change_dir / "specs" / "footer-logo").mkdir(parents=True, exist_ok=True)
    (change_dir / "proposal.md").write_text(
        "## Why\nUpdate footer logo\n\n## What Changes\n- Add footer-logo.svg\n\n"
        "## Capabilities\n\n### New Capabilities\n- `footer-logo`: Footer SVG asset\n\n## Impact\n- frontend\n",
        encoding="utf-8",
    )
    (change_dir / "design.md").write_text(
        "## Context\nFooter logo\n\n## Goals / Non-Goals\n- Goals: Add SVG\n\n"
        "## Decisions\n- Decision: Inline SVG file\n",
        encoding="utf-8",
    )
    (change_dir / "specs" / "footer-logo" / "spec.md").write_text(
        "## ADDED Requirements\n\n### Requirement: Footer SVG\n"
        "The footer SHALL render the SVG logo.\n\n#### Scenario: Logo rendered\n"
        "- **WHEN** the footer loads\n- **THEN** `footer-logo.svg` is present\n",
        encoding="utf-8",
    )
    (change_dir / "tasks.md").write_text(
        "## 1. Implementation\n\n- [ ] 1.1 Add `footer-logo.svg`\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=worktree, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=worktree, check=True)
    subprocess.run(["git", "push", "-q", "-u", "origin", "HEAD:main"], cwd=worktree, check=True)
    subprocess.run(["git", "branch", "-f", "main", "HEAD"], cwd=worktree, check=True)
    subprocess.run(["git", "checkout", "-q", "-b", "feat/254"], cwd=worktree, check=True)
    base_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=worktree, text=True).strip()

    billed_generations: list[dict[str, Any]] = []
    lock = threading.Lock()
    counter = {"n": 0}

    class SimulatedFullFlowProvider(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            with lock:
                counter["n"] += 1
                ordinal = counter["n"]
            tools = payload.get("tools", [])
            messages = payload.get("messages", [])
            tool_result_present = any(m.get("role") == "tool" for m in messages)
            prompt_blob = "\n".join(
                str(m.get("content", "")) for m in messages if m.get("role") in {"user", "system"}
            )
            model = payload.get("model")

            if not tools:
                gen_id = f"gen-title-{ordinal}"
                usage = {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12, "cost": 0.0001}
                billed_generations.append({"stage": "TITLE", "id": gen_id, **usage})
                chunks = (
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Stage ok"}, "finish_reason": None}],
                    },
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": usage,
                    },
                )
            elif "Assess this Request's implementation complexity" in prompt_blob:
                gen_id = f"gen-validate-{ordinal}"
                usage = {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50, "cost": 0.0004}
                billed_generations.append({"stage": "VALIDATE", "id": gen_id, **usage})
                chunks = (
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "role": "assistant",
                                    "content": '{"complexity":"low","evidence":"single SVG asset"}',
                                },
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": usage,
                    },
                )
            elif "READY_TO_MERGE|CHANGES_REQUIRED" in prompt_blob or "OpenSpec Verify" in prompt_blob:
                gen_id = f"gen-verify-{ordinal}"
                usage = {"prompt_tokens": 150, "completion_tokens": 30, "total_tokens": 180, "cost": 0.0014}
                billed_generations.append({"stage": "VERIFY", "id": gen_id, **usage})
                chunks = (
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "role": "assistant",
                                    "content": '{"verdict":"READY_TO_MERGE","summary":"ok","findings":[]}',
                                },
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": usage,
                    },
                )
            elif "minime-pr-preparer" in prompt_blob:
                gen_id = f"gen-pr-{ordinal}"
                usage = {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60, "cost": 0.0004}
                billed_generations.append({"stage": "PR_PREPARE", "id": gen_id, **usage})
                chunks = (
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "role": "assistant",
                                    "content": '{"title":"feat: footer logo","body":"Refs #254"}',
                                },
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": usage,
                    },
                )
            elif tool_result_present:
                gen_id = f"gen-apply-{ordinal}"
                usage = {"prompt_tokens": 110, "completion_tokens": 30, "total_tokens": 140, "cost": 0.0010}
                billed_generations.append({"stage": "APPLY", "id": gen_id, **usage})
                chunks = (
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [{"index": 0, "delta": {"role": "assistant", "content": "COMPLETE"}, "finish_reason": None}],
                    },
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": usage,
                    },
                )
            else:
                gen_id = f"gen-apply-tool-{ordinal}"
                usage = {"prompt_tokens": 90, "completion_tokens": 10, "total_tokens": 100, "cost": 0.0009}
                billed_generations.append({"stage": "APPLY_TOOL", "id": gen_id, **usage})
                cmd = (
                    "mkdir -p tests && "
                    "cat <<'SVG' > footer-logo.svg\n"
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/></svg>\n'
                    "SVG\n"
                    "cat <<'PYTEST' > tests/test_footer_svg.py\n"
                    "from pathlib import Path\n\n"
                    "def test_footer_logo_svg():\n"
                    "    svg = Path('footer-logo.svg').read_text(encoding='utf-8').strip()\n"
                    "    assert svg == '<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\"><circle cx=\"12\" cy=\"12\" r=\"10\"/></svg>'\n"
                    "PYTEST\n"
                    f"sed -i 's/- \\[ \\]/- [x]/' openspec/changes/{change_name}/tasks.md && "
                    f"git add footer-logo.svg tests/test_footer_svg.py openspec/changes/{change_name}/tasks.md && "
                    "git commit -q -m 'feat: add footer-logo.svg'"
                )
                chunks = (
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
                    },
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "apply-svg-write",
                                            "type": "function",
                                            "function": {"name": "bash", "arguments": json.dumps({"command": cmd})},
                                        }
                                    ]
                                },
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": gen_id,
                        "object": "chat.completion.chunk",
                        "created": ordinal,
                        "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                        "usage": usage,
                    },
                )

            body = b"".join(_stream(item) for item in chunks) + b"data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    receiver = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedFullFlowProvider)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()

    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
    account_key = "simulated-full-flow-key"
    account_fingerprint = hashlib.sha256(account_key.encode()).hexdigest()
    monkeypatch.setenv("TEST_OPENROUTER_API_KEY", account_key)

    app_config = AppConfig(
        providers={
            "openrouter": ProviderConfig(
                base_url=f"http://127.0.0.1:{receiver.server_port}/v1",
                api_key_env="TEST_OPENROUTER_API_KEY",
            )
        }
    )
    monkeypatch.setattr("minime.config.load_config", lambda: app_config)
    monkeypatch.setattr("minime.services.agent_runner.load_config", lambda: app_config)

    engine = create_engine(database_url, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id = f"multiplo-e2e-{uuid4().hex[:8]}"
    snapshot_id, run_id, job_id = (str(uuid4()) for _ in range(3))
    model = "openrouter/minimax/minimax-m4"
    capacity_adapter = get_provider_adapter("openrouter", app_config)
    now = datetime.now(UTC)

    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Real OpenCode E2E",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "model_id": model,
                            "provider_id": "openrouter",
                            "harness_id": "opencode",
                            "route": "openrouter",
                        },
                        "execution": {
                            "agent_id": "opencode",
                            "model_id": model,
                            "provider_id": "openrouter",
                            "harness_id": "opencode",
                            "route": "openrouter",
                        },
                    },
                )
            )
            uow.flush()
            uow.project_managed_repository_bindings.save(
                ProjectManagedRepositoryBinding(
                    project_id=project_id,
                    canonical_repository_identity="github.com/pilopia/multiplo",
                    managed_repository_root=str(worktree),
                    worktree_parent_dir=str(tmp_path),
                )
            )
            uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name=change_name,
                    implementer_role="execution",
                )
            )
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity=model,
                    routed_model_identity=model,
                    prompt_price_per_token=Decimal("0.0000008"),
                    output_price_per_token=Decimal("0.0000031"),
                    source="operator_verified",
                    provider="openrouter",
                    account_fingerprint=account_fingerprint,
                    billing_origin="openrouter",
                )
            )
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id=change_name,
                    payload={
                        "provider": "openrouter",
                        "model": model,
                        "account_fingerprint": account_fingerprint,
                        "source_invocation_id": "cap-e2e-full-1",
                        "quota_scope": "openrouter_api_key_effective_budget",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=60)).isoformat(),
                        "source": capacity_adapter.capacity_source_signal.value,
                        "ordinary_usage_allowed": True,
                        "available_budget_usd": "10.00",
                        "state": "AVAILABLE",
                    },
                    timestamp=now,
                )
            )
            uow.orchestration_runs.save(
                OrchestrationRun(
                    run_id=run_id,
                    project_id=project_id,
                    issue_number=254,
                    change_name=change_name,
                    base_sha=base_sha,
                    active_job_id=job_id,
                    branch_name="feat/254",
                    worktree_path=str(worktree),
                    current_stage=OrchestrationStage.VALIDATING,
                    stop_details={
                        "complexity": "low",
                        "issue_number": 254,
                        "issue_title": "Logo",
                        "request_normalization": {"normalized_body": "Update footer logo"},
                    },
                )
            )
            uow.commit()

        runner = CliAgentRunner()
        orig_run = runner.run

        async def _local_provider_run(**kwargs):
            kwargs["allow_insecure_local_provider"] = True
            return await orig_run(**kwargs)

        runner.run = _local_provider_run  # type: ignore[method-assign]

        github = MagicMock()
        github.get_issue = AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github",
                data={"number": 254, "title": "Logo", "body": "Update footer logo", "state": "open"},
            )
        )
        github.get_default_branch = AsyncMock(return_value="main")
        github.push_branch = MagicMock(
            side_effect=lambda **kw: ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github",
                data=kw["candidate_sha"],
            )
        )
        github.create_pull_request = AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github",
                data={
                    "number": 99,
                    "html_url": "https://github.com/Pilopia/multiplo/pull/99",
                    "title": "feat: footer logo",
                },
            )
        )
        wt_mgr = MagicMock(spec=WorktreeManager)
        wt_info = WorktreeInfo(path=worktree, branch_name="feat/254", base_sha=base_sha)
        wt_mgr.ensure_worktree = AsyncMock(return_value=wt_info)
        wt_mgr.create_request_worktree = AsyncMock(return_value=wt_info)

        with Session() as coord_session:
            coord_uow = PostgresPersistenceUnitOfWork(coord_session)
            coordinator = NativeOrchestrationCoordinator(
                uow_factory=lambda: coord_uow,
                github_adapter=github,
                worktree_manager=wt_mgr,
                agent_runner=runner,
                semantic_pr_agent=True,
            )

            final_res = None
            for _ in range(6):
                final_res = await coordinator._execute_project_request_once(
                    project_id,
                    target_run_id=run_id,
                    thinker_provider="opencode",
                    implementer_provider="opencode",
                )
                if (
                    final_res.current_stage == OrchestrationStage.PR1_PENDING
                    and github.create_pull_request.await_count >= 1
                ):
                    break

        assert final_res is not None
        assert final_res.current_stage == OrchestrationStage.PR1_PENDING, (
            f"final_res={final_res!r}, billed={billed_generations!r}"
        )
        assert github.create_pull_request.await_count == 1, (
            f"final_res={final_res!r}, billed={billed_generations!r}"
        )

        # 1. Verify SVG exists in the committed candidate HEAD.
        svg_in_head = subprocess.check_output(
            ["git", "show", "HEAD:footer-logo.svg"], cwd=worktree, text=True
        )
        assert "<svg " in svg_in_head and 'viewBox="0 0 24 24"' in svg_in_head

        # 2. Reconcile simulated HTTP provider responses -> Postgres ledger -> API -> UI chart overview.
        simulated_total = sum(Decimal(str(g["cost"])) for g in billed_generations).quantize(
            Decimal("0.000001")
        )
        assert simulated_total == Decimal("0.004500")
        assert [g["stage"] for g in billed_generations if g["stage"] not in {"TITLE", "APPLY_TOOL"}] == [
            "VALIDATE",
            "APPLY",
            "VERIFY",
            "PR_PREPARE",
        ]
        expected_tokens = sum(int(g["total_tokens"]) for g in billed_generations)

        with Session() as read_session:
            read_uow = PostgresPersistenceUnitOfWork(read_session)
            ledger_payload = get_budget_usage(read_uow, project_id)
            assert len(ledger_payload["ledger"]) == 4
            ledger_total = sum(
                Decimal(str(row["amount_usd"])) for row in ledger_payload["ledger"]
            ).quantize(Decimal("0.000001"))
            assert ledger_total == simulated_total == Decimal("0.004500")

            app.dependency_overrides[get_uow] = lambda: read_uow
            app.dependency_overrides[get_current_operator] = lambda: AuthorizedOperator(
                email="auditor@example.com",
                display_name="Auditor",
                is_active=True,
            )
            try:
                client = TestClient(app)
                api_usage = client.get(f"/budget/usage?project_id={project_id}")
                assert api_usage.status_code == 200
                api_model_row = api_usage.json()["token_usage_by_model"][model]
                assert Decimal(str(api_model_row["amount_usd"])) == Decimal("0.004500")
                assert api_model_row["total_tokens"] == expected_tokens

                ui_overview = client.get(f"/api/v1/dashboard/overview?project_id={project_id}")
                assert ui_overview.status_code == 200
                cost_chart = ui_overview.json()["cost"]
                assert cost_chart["status"] == "available"
                assert cost_chart["providers"][0]["provider"] == "openrouter"
                assert Decimal(cost_chart["providers"][0]["amount_usd"]) == Decimal("0.004500")
                series_total = sum(
                    Decimal(p["amount_usd"]) for p in cost_chart["series"]
                ).quantize(Decimal("0.000001"))
                assert series_total == Decimal("0.004500")

                keep_trace_file = os.environ.get("MINIME_E2E_KEEP_TRACE_FILE")
                if keep_trace_file:
                    candidate_sha = subprocess.check_output(
                        ["git", "rev-parse", "HEAD"], cwd=worktree, text=True
                    ).strip()
                    Path(keep_trace_file).write_text(
                        json.dumps(
                            {
                                "project_id": project_id,
                                "run_id": run_id,
                                "candidate_sha": candidate_sha,
                                "svg_in_head": svg_in_head.strip(),
                                "ledger_total_usd": str(ledger_total),
                                "api_amount_usd": str(api_model_row["amount_usd"]),
                                "ui_overview_amount_usd": str(cost_chart["providers"][0]["amount_usd"]),
                            }
                        ),
                        encoding="utf-8",
                    )
            finally:
                app.dependency_overrides.clear()
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=2)
        if not os.environ.get("MINIME_E2E_KEEP_TRACE_FILE"):
            with engine.begin() as conn:
                conn.execute(text("delete from budget_ledger where project_id=:id"), {"id": project_id})
                conn.execute(text("delete from budget_reservations where project_id=:id"), {"id": project_id})
                conn.execute(text("delete from orchestration_stage_events where run_id=:id"), {"id": run_id})
                conn.execute(text("delete from events where project_id=:id"), {"id": project_id})
                conn.execute(text("delete from orchestration_runs where id=:id"), {"id": run_id})
                conn.execute(text("delete from jobs where project_id=:id"), {"id": project_id})
                conn.execute(text("delete from openrouter_pricing_snapshots where id=:id"), {"id": snapshot_id})
                conn.execute(
                    text("delete from project_managed_repository_bindings where project_id=:id"),
                    {"id": project_id},
                )
                conn.execute(text("delete from projects where id=:id"), {"id": project_id})
        engine.dispose()


@pytest.mark.asyncio
async def test_validating_recovery_real_postgres_and_opencode_e2e(tmp_path: Path, monkeypatch):
    """End-to-end VALIDATING recovery from settled #254-like state using real PG + OpenCode."""
    if sys.platform != "linux" or not shutil.which("opencode") or not shutil.which("bwrap"):
        pytest.skip("requires real OpenCode and Bubblewrap inside isolated Linux")
    database_url = os.environ.get("MINIME_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("MINIME_TEST_DATABASE_URL must target isolated PostgreSQL")

    import asyncio
    from contextlib import nullcontext
    from unittest.mock import AsyncMock

    import httpx

    from minime.api.app import (
        app,
        get_current_operator,
        get_uow,
        github_adapter_registry,
    )
    from minime.cli.main import _select_active_scheduler_projects
    from minime.domain.enums import ProjectStatus, ProviderHealthStatus
    from minime.domain.models import (
        AuthorizedOperator,
        BudgetReservation,
        ProjectManagedRepositoryBinding,
        ProviderHealth,
    )
    from minime.services.budget_service import ObservedCost, ObservedCostSettlementService
    from minime.services.worktree_manager import WorktreeInfo, WorktreeManager

    engine = create_engine(database_url, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id, job_id, snapshot_id, run_id = (str(uuid4()) for _ in range(4))
    account_key = "simulated-provider-key"
    account_fingerprint = hashlib.sha256(account_key.encode()).hexdigest()
    model = "openrouter/minimax/minimax-m4"
    change_name = "chg-254-logo"

    received: list[dict] = []
    validate_json = json.dumps(
        {
            "complexity": "high",
            "evidence": "Single SVG logo asset replacement in footer.",
            "feasibility_status": "FEASIBLE",
            "task_feasibility": [{"task_id": "1.1", "feasible": True, "reason": "Direct SVG swap"}],
            "scenario_coverage": [{"scenario": "Footer logo", "covered": True}],
            "feasibility_blockers": [],
            "feasibility_actions": [],
        }
    )

    class SimulatedProvider(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            payload = json.dumps(
                {"data": {"label": "sim", "usage": 0.0, "limit": 10.0, "limit_remaining": 10.0}}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            payload_text = json.dumps(payload).lower()
            is_validate = "complexity" in payload_text and "generate a title" not in payload_text
            received.append(
                {
                    "model": payload.get("model"),
                    "gateway": self.headers.get("X-MiniMe-Budget-Gateway"),
                    "is_validate": is_validate,
                }
            )
            if not is_validate:
                stop_json = '{"verdict":"NEEDS_CHANGES","summary":"stop","findings":[{"severity":"major","message":"stop"}]}'
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for c in (
                    {"id": "pr-stop", "object": "chat.completion.chunk", "created": int(datetime.now(UTC).timestamp()), "model": payload.get("model"), "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]},
                    {"id": "pr-stop", "object": "chat.completion.chunk", "created": int(datetime.now(UTC).timestamp()), "model": payload.get("model"), "choices": [{"index": 0, "delta": {"content": stop_json}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12, "cost": 0.0001}},
                ):
                    self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")
                return
            chunks = (
                {
                    "id": "validate-sim-1",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": payload.get("model"),
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"role": "assistant", "content": validate_json},
                            "finish_reason": None,
                        }
                    ],
                },
                {
                    "id": "validate-sim-1",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": payload.get("model"),
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 24, "completion_tokens": 8, "total_tokens": 32, "cost": 0.0011},
                },
            )
            body = (
                b"".join(f"data: {json.dumps(chunk)}\n\n".encode() for chunk in chunks)
                + b"data: [DONE]\n\n"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    receiver = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedProvider)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{receiver.server_port}/v1"

    try:
        repo_root = tmp_path / "repo"
        worktree = tmp_path / "wt"
        for d in (repo_root, worktree):
            (d / "openspec" / "config.yaml").parent.mkdir(parents=True, exist_ok=True)
            (d / "openspec" / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")
            cdir = d / "openspec" / "changes" / change_name
            (cdir / "specs" / "footer-logo").mkdir(parents=True, exist_ok=True)
            (cdir / "proposal.md").write_text(
                "## Why\nUpdate footer logo\n\n## What Changes\n- Add footer-logo.svg\n\n"
                "## Capabilities\n\n### New Capabilities\n- `footer-logo`: Footer SVG asset\n\n## Impact\n- frontend\n",
                encoding="utf-8",
            )
            (cdir / "design.md").write_text(
                "## Context\nFooter logo\n\n## Goals / Non-Goals\n- Goals: Add SVG\n\n"
                "## Decisions\n- Decision: Inline SVG file\n",
                encoding="utf-8",
            )
            (cdir / "specs" / "footer-logo" / "spec.md").write_text(
                "## ADDED Requirements\n\n### Requirement: Footer SVG\n"
                "The footer SHALL render the SVG logo.\n\n#### Scenario: Logo rendered\n"
                "- **WHEN** the footer loads\n- **THEN** `footer-logo.svg` is present\n",
                encoding="utf-8",
            )
            (cdir / "tasks.md").write_text(
                "## 1. Implementation\n\n- [ ] 1.1 Add `footer-logo.svg`\n",
                encoding="utf-8",
            )
            skill_file = d / ".agents" / "skills" / "openspec-propose" / "SKILL.md"
            skill_file.parent.mkdir(parents=True, exist_ok=True)
            skill_file.write_text("# openspec-propose\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=d, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=d, check=True)
            subprocess.run(["git", "config", "user.name", "T"], cwd=d, check=True)
            subprocess.run(["git", "add", "."], cwd=d, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=d, check=True)
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=worktree, text=True).strip()

        runtime_root = tmp_path.parent / f"{tmp_path.name}-runtime"
        runtime_root.mkdir(exist_ok=True)
        monkeypatch.setenv("MINIME_RUNTIME_ROOT", str(runtime_root))
        monkeypatch.setenv("TEST_OPENROUTER_API_KEY", account_key)
        monkeypatch.setenv("OPENROUTER_API_KEY", account_key)
        from minime.config import load_config as real_load_config

        base_cfg = real_load_config()
        cfg = base_cfg.model_copy(
            update={
                "providers": {
                    **base_cfg.providers,
                    "openrouter": ProviderConfig(
                        type="openrouter",
                        base_url=base_url,
                        api_key_env="TEST_OPENROUTER_API_KEY",
                        opencode=OpenCodeCapabilityConfig(
                            enabled=True,
                            allowed_models=[model],
                            stage_max_cost_usd=None,
                        ),
                    ),
                },
                "openrouter": OpenRouterConfig(
                    api_key_env="TEST_OPENROUTER_API_KEY", base_url=base_url
                ),
            }
        )
        orig_runner_run = CliAgentRunner.run

        async def _allow_local_run(self, *args, **kwargs):
            kwargs["allow_insecure_local_provider"] = True
            return await orig_runner_run(self, *args, **kwargs)

        monkeypatch.setattr(CliAgentRunner, "run", _allow_local_run)
        monkeypatch.setattr("minime.config.load_config", lambda *_a, **_kw: cfg)
        monkeypatch.setattr("minime.services.agent_runner.load_config", lambda *_a, **_kw: cfg)
        monkeypatch.setattr(
            NativeOrchestrationCoordinator,
            "_run_proposal_review",
            AsyncMock(return_value=False),
        )
        monkeypatch.setattr(
            "minime.services.provider_health_service.ProviderHealthService.refresh_capacity_from_read_only_source",
            AsyncMock(return_value=True),
        )

        run_stub = OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            issue_number=254,
            change_name=change_name,
            base_sha=sha,
            current_candidate_sha=sha,
            current_stage=OrchestrationStage.VALIDATING,
            is_active=True,
            stop_details={"issue_number": 254, "issue_title": "Logo", "issue_body": "Update logo"},
        )
        context_hashes = NativeOrchestrationCoordinator._classification_context_hashes(
            run_stub, 254, "Logo", "Update logo"
        )
        prior_attempt = {
            "attempt_id": "att-billed-254",
            "status": "PREFLIGHT_FAILED",
            "exit_code": 0,
            "context_hashes": context_hashes,
            "candidate_sha": sha,
            "cost_evidence": {
                "provider": "openrouter",
                "amount_usd": "0.05",
                "usage_identity": f"usage:prior:{run_id}",
                "observed_at": datetime.now(UTC).isoformat(),
            },
        }

        profiles = {
            role_key: {
                "agent_id": "opencode",
                "model_id": model,
                "provider_id": "openrouter",
                "harness_id": "opencode",
                "route": "openrouter",
            }
            for role_key in ("thinking", "execution", "independent_review", "fallback")
        }
        with Session() as seed_session:
            seed_uow = PostgresPersistenceUnitOfWork(seed_session)
            seed_uow.provider_health.save(
                ProviderHealth(provider="opencode", status=ProviderHealthStatus.AVAILABLE)
            )
            seed_uow.provider_health.save(
                ProviderHealth(provider="openrouter", status=ProviderHealthStatus.AVAILABLE)
            )
            seed_uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo",
                    repository="Pilopia/multiplo",
                    status=ProjectStatus.PAUSED,
                    agent_profiles=profiles,
                )
            )
            seed_uow.project_managed_repository_bindings.save(
                ProjectManagedRepositoryBinding(
                    project_id=project_id,
                    canonical_repository_identity="github.com/pilopia/multiplo",
                    managed_repository_root=str(repo_root),
                    worktree_parent_dir=str(tmp_path),
                )
            )
            seed_uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name=change_name,
                    implementer_role="thinking",
                    base_sha=sha,
                    candidate_sha=sha,
                    current_executor="openrouter",
                )
            )
            seed_uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    model_id=model,
                    canonical_model_identity=model,
                    routed_model_identity=model,
                    provider="openrouter",
                    account_fingerprint=account_fingerprint,
                    billing_origin="openrouter",
                    currency="USD",
                    prompt_price_per_token=Decimal("0.000001"),
                    output_price_per_token=Decimal("0.000002"),
                    observed_at=datetime.now(UTC),
                    is_verified=True,
                )
            )
            seed_uow.flush()
            seed_uow.events.save(
                Event(
                    project_id=project_id,
                    change_id=change_name,
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    payload={
                        "provider": "openrouter",
                        "model": model,
                        "account_fingerprint": account_fingerprint,
                        "source": get_provider_adapter("openrouter").capacity_source_signal.value,
                        "source_invocation_id": f"cap-{run_id}",
                        "observed_at": datetime.now(UTC).isoformat(),
                        "expires_at": (datetime.now(UTC) + timedelta(seconds=45)).isoformat(),
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "quota_scope": "openrouter_informational_unbounded",
                        "available_budget_usd": "10.00",
                    },
                )
            )
            prior_res_id = str(uuid4())
            seed_uow.budget_reservations.save(
                BudgetReservation(
                    reservation_id=prior_res_id,
                    project_id=project_id,
                    job_id=job_id,
                    run_id=run_id,
                    change_id=change_name,
                    role="thinking",
                    canonical_model_identity=model,
                    reserved_amount_usd=Decimal("0"),
                    status="SETTLED",
                    pricing_snapshot_id=snapshot_id,
                    correlation_id=f"opencode-stage:{run_id}:VALIDATE:thinking",
                    provider="openrouter",
                    account_fingerprint=account_fingerprint,
                    stage="VALIDATE",
                    billing_origin="openrouter",
                    idempotency_key=f"opencode-stage:{run_id}:VALIDATE:thinking",
                )
            )
            ObservedCostSettlementService(seed_uow).settle(
                ObservedCost(
                    project_id=project_id,
                    job_id=job_id,
                    change_id=change_name,
                    provider="openrouter",
                    model=model,
                    amount_usd=Decimal("0.050000"),
                    usage_identity=f"usage:prior:{run_id}",
                    observed_at=datetime.now(UTC),
                    source="openrouter",
                    role="thinking",
                )
            )
            seed_uow.orchestration_runs.save(
                OrchestrationRun(
                    run_id=run_id,
                    project_id=project_id,
                    issue_number=254,
                    change_name=change_name,
                    base_sha=sha,
                    current_candidate_sha=sha,
                    active_job_id=job_id,
                    current_stage=OrchestrationStage.VALIDATING,
                    is_active=True,
                    stop_details={
                        "issue_number": 254,
                        "issue_title": "Logo",
                        "issue_body": "Update logo",
                        "request_normalization": {"normalized_body": "Update logo"},
                        "complexity_attempts": [prior_attempt],
                        "complexity_assessment": prior_attempt,
                        "complexity_cost_settlement": {
                            "status": "SETTLED",
                            "stage": "VALIDATE",
                            "attempt_id": "att-billed-254",
                        },
                    },
                )
            )
            seed_uow.commit()

        class _FakeWt(WorktreeManager):
            async def create_request_worktree(self, *_a, **_kw):
                return WorktreeInfo(path=worktree, branch_name="feat/254", base_sha=sha)

        # 1. General scheduler queue skips PAUSED project & default pause returns PAUSED with 0 calls
        with Session() as s1:
            uow1 = PostgresPersistenceUnitOfWork(s1)
            from minime.services.capacity_lifecycle_service import CapacityLifecycleService

            assert CapacityLifecycleService(uow1).can_admit_change(project_id) == (True, None)
            paused_proj = uow1.projects.get_by_id(project_id)
            assert paused_proj.status == ProjectStatus.PAUSED
            assert _select_active_scheduler_projects([paused_proj], uow1.orchestration_runs) == []
            runner1 = CliAgentRunner.for_project_profiles(profiles, config=cfg)
            coord1 = NativeOrchestrationCoordinator(
                uow_factory=lambda: uow1,
                github_adapter=None,
                worktree_manager=_FakeWt(repo_root, uow=uow1),
                agent_runner=runner1,
            )
            paused = await coord1._execute_project_request_once(
                project_id, target_run_id=run_id, thinker_provider="opencode", implementer_provider="opencode"
            )
            assert paused.status == "PAUSED"
            assert "already assessed" in paused.message
            assert len(received) == 0

        # 2. Official FastAPI endpoints: authorize once (409 on diff ID) + dispatch via /requests/run while PAUSED
        monkeypatch.setattr(github_adapter_registry, "acquire", lambda *_a, **_kw: nullcontext(None))
        monkeypatch.setattr("minime.services.worktree_manager.WorktreeManager.create_request_worktree", AsyncMock(return_value=WorktreeInfo(path=worktree, branch_name="feat/254", base_sha=sha)))
        scheduled_tasks: list[asyncio.Task] = []
        orig_create_task = asyncio.create_task

        def _capture_task(coro, *args, **kwargs):
            t = orig_create_task(coro, *args, **kwargs)
            scheduled_tasks.append(t)
            return t

        monkeypatch.setattr(asyncio, "create_task", _capture_task)
        def _override_uow():
            with Session() as s:
                yield PostgresPersistenceUnitOfWork(s)

        app.dependency_overrides[get_uow] = _override_uow
        app.dependency_overrides[get_current_operator] = lambda: AuthorizedOperator(
            email="op@example.com", display_name="Op", is_active=True
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                r_ok = await client.post(
                    f"/api/v1/projects/{project_id}/runs/{run_id}/validating-recovery-authorizations",
                    json={"prior_attempt_id": "att-billed-254", "action_request_id": "auth-e2e-1"},
                )
                assert r_ok.status_code == 200, r_ok.json()
                r_dup = await client.post(
                    f"/api/v1/projects/{project_id}/runs/{run_id}/validating-recovery-authorizations",
                    json={"prior_attempt_id": "att-billed-254", "action_request_id": "auth-e2e-2-diff"},
                )
                assert r_dup.status_code == 409
                r_run = await client.post(
                    f"/api/v1/projects/{project_id}/requests/run",
                    json={
                        "target_run_id": run_id,
                        "validating_recovery_authorization_id": "auth-e2e-1",
                        "idempotency_key": f"rec-run-{run_id}",
                    },
                )
                assert r_run.status_code == 202, r_run.json()
        finally:
            app.dependency_overrides.clear()
        if scheduled_tasks:
            await asyncio.gather(*scheduled_tasks)

        # 3. Concurrent execution after official dispatch -> 0 additional dispatches (at most 1 total)
        def _run_worker_sync():
            async def _run():
                with Session() as ws:
                    wuow = PostgresPersistenceUnitOfWork(ws)
                    wrunner = CliAgentRunner.for_project_profiles(profiles, config=cfg)
                    wcoord = NativeOrchestrationCoordinator(
                        uow_factory=lambda: wuow,
                        github_adapter=None,
                        worktree_manager=_FakeWt(repo_root, uow=wuow),
                        agent_runner=wrunner,
                    )
                    return await wcoord._execute_project_request_once(
                        project_id,
                        target_run_id=run_id,
                        validating_recovery_authorization_id="auth-e2e-1",
                        thinker_provider="opencode",
                        implementer_provider="opencode",
                    )

            return asyncio.run(_run())

        res_a, res_b = await asyncio.gather(
            asyncio.to_thread(_run_worker_sync),
            asyncio.to_thread(_run_worker_sync),
        )
        with Session() as ds:
            _ca = PostgresPersistenceUnitOfWork(ds).orchestration_runs.get_by_id(run_id).stop_details.get("complexity_assessment")
        assert len([r for r in received if r["is_validate"]]) == 1, (
            res_a.message,
            res_b.message,
            _ca.get("preflight_error"),
            _ca.get("diagnostic_output"),
        )
        assert all(r.current_stage == OrchestrationStage.PROPOSAL_REVIEW for r in (res_a, res_b))

        # 4. Verify project stayed PAUSED, old SETTLED untouched, new reservation + exact ledger charge recorded once
        with Session() as verify_s:
            verify_uow = PostgresPersistenceUnitOfWork(verify_s)
            verified_proj = verify_uow.projects.get_by_id(project_id)
            assert verified_proj.status == ProjectStatus.PAUSED
            assert _select_active_scheduler_projects([verified_proj], verify_uow.orchestration_runs) == []
            reservations = verify_uow.budget_reservations.list_by_project(project_id)
            by_key = {r.idempotency_key: r for r in reservations}
            old_res = by_key[f"opencode-stage:{run_id}:VALIDATE:thinking"]
            new_res = by_key[f"opencode-stage:{run_id}:VALIDATE:thinking:recovery:auth-e2e-1"]
            assert old_res.status == "SETTLED"
            assert old_res.consumed_requests == 0
            assert new_res.status == "RESERVED"
            assert new_res.consumed_requests >= 1
            assert new_res.consumed_amount_usd > Decimal("0")
            ledger_entries = verify_uow.budget_ledger.list_by_project(project_id)
            stored_run = verify_uow.orchestration_runs.get_by_id(run_id)
            assert len(ledger_entries) == 2, (
                ledger_entries,
                stored_run.stop_details.get("complexity_cost_settlement"),
                stored_run.stop_details["complexity_assessment"].get("cost_evidence"),
            )
            new_entries = [e for e in ledger_entries if e.usage_identity != f"usage:prior:{run_id}"]
            assert len(new_entries) == 1
            assert new_entries[0].amount_usd == Decimal("0.001200")
            assert new_entries[0].job_id == job_id
            stored_run = verify_uow.orchestration_runs.get_by_id(run_id)
            assert stored_run.stop_details["complexity_assessment"]["status"] == "VALID"
            assert stored_run.stop_details["complexity_assessment"]["complexity"] == "high"
            assert stored_run.stop_details["complexity_assessment"]["evidence"]
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=2)
        with engine.begin() as conn:
            conn.execute(text("delete from operator_action_records where run_id=:id"), {"id": run_id})
            conn.execute(text("delete from budget_ledger where project_id=:id"), {"id": project_id})
            conn.execute(text("delete from budget_reservations where project_id=:id"), {"id": project_id})
            conn.execute(text("delete from orchestration_stage_events where run_id=:id"), {"id": run_id})
            conn.execute(text("delete from events where project_id=:id"), {"id": project_id})
            conn.execute(text("delete from orchestration_runs where id=:id"), {"id": run_id})
            conn.execute(text("delete from jobs where project_id=:id"), {"id": project_id})
            conn.execute(text("delete from openrouter_pricing_snapshots where id=:id"), {"id": snapshot_id})
            conn.execute(text("delete from project_managed_repository_bindings where project_id=:id"), {"id": project_id})
            conn.execute(text("delete from projects where id=:id"), {"id": project_id})
        engine.dispose()
