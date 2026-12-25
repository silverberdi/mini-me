"""Isolated PostgreSQL tests for transactional native-stage Job binding before OpenCode preflight."""

from __future__ import annotations

import hashlib
import os
import subprocess
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from minime.adapters.provider_adapter import CapacityObservation
from minime.config import AppConfig, OpenCodeCapabilityConfig, ProjectConfig, ProviderConfig
from minime.db.repository import PostgresPersistenceUnitOfWork
from minime.domain.enums import (
    CapacitySignalSource,
    EventType,
    ExternalOutcome,
    ExternalReasonCode,
    OrchestrationStage,
    RetrySafety,
)
from minime.domain.models import (
    BudgetReservation,
    Event,
    ExternalActionResult,
    Job,
    OpenRouterPricingSnapshot,
    OrchestrationRun,
    Project,
    ProjectManagedRepositoryBinding,
)
from minime.services.agent_runner import AgentExecutionResult, CliAgentRunner
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
from minime.services.worktree_manager import WorktreeInfo, WorktreeManager

DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="MINIME_TEST_DATABASE_URL must target an isolated PostgreSQL test database",
)


def _cleanup_postgres_rows(engine, *, project_id: str, run_id: str, snapshot_id: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("delete from budget_reservations where project_id = :project_id"),
            {"project_id": project_id},
        )
        connection.execute(
            text("delete from operator_action_records where project_id = :project_id"),
            {"project_id": project_id},
        )
        connection.execute(
            text("delete from orchestration_external_actions where run_id = :run_id"),
            {"run_id": run_id},
        )
        connection.execute(
            text("delete from orchestration_stage_events where run_id = :run_id"),
            {"run_id": run_id},
        )
        connection.execute(
            text("delete from orchestration_runs where id = :run_id"),
            {"run_id": run_id},
        )
        connection.execute(
            text("delete from jobs where project_id = :project_id"),
            {"project_id": project_id},
        )
        connection.execute(
            text("delete from openrouter_pricing_snapshots where id = :snapshot_id"),
            {"snapshot_id": snapshot_id},
        )
        connection.execute(
            text("delete from events where project_id = :project_id"),
            {"project_id": project_id},
        )
        connection.execute(
            text("delete from project_managed_repository_bindings where project_id = :project_id"),
            {"project_id": project_id},
        )
        connection.execute(
            text("delete from projects where id = :project_id"),
            {"project_id": project_id},
        )


@pytest.mark.asyncio
async def test_native_explore_binds_job_and_dispatches_opencode_without_duplication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, prior_attempt_id = (str(uuid4()) for _ in range(3))
    api_key = "simulated-openrouter-key"
    account = hashlib.sha256(api_key.encode()).hexdigest()
    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    managed_root = tmp_path / "worktrees"
    managed_root.mkdir()
    skill_dir = repo_dir / ".agents" / "skills" / "openspec-explore"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# OpenCode Explore\n")
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)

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

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Isolated",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "provider_id": "openrouter",
                            "model_id": "openrouter/minimax/minimax-m4",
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
                    canonical_model_identity="openrouter/minimax/minimax-m4",
                    routed_model_identity="openrouter/minimax/minimax-m4",
                    prompt_price_per_token=Decimal("0.0000008"),
                    output_price_per_token=Decimal("0.0000031"),
                    additional_cost_per_request=Decimal("0"),
                    source="openrouter_catalog_api",
                    provider="openrouter",
                    account_fingerprint=account,
                    billing_origin="openrouter",
                )
            )
            now = datetime.now(UTC)
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="request-254-footer-svg",
                    payload={
                        "provider": "openrouter",
                        "model": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": "provider_read_only_capacity",
                        "source_invocation_id": "simulated-probe",
                        "quota_scope": "openrouter_api_key_effective_budget",
                        "available_budget_usd": "1.6221446709999991",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=60)).isoformat(),
                    },
                    timestamp=now,
                )
            )
            uow.orchestration_runs.save(
                OrchestrationRun(
                    run_id=run_id,
                    project_id=project_id,
                    change_name="request-254-footer-svg",
                    base_sha="main",
                    current_stage=OrchestrationStage.EXPLORING,
                    resumable_stage=OrchestrationStage.EXPLORING,
                    active_job_id=None,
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

        async def _simulated_read_only_obs(*args, **kwargs):
            ts = datetime.now(UTC)
            return CapacityObservation(
                provider="openrouter",
                ordinary_usage_allowed=True,
                observed_at=ts,
                expires_at=ts + timedelta(seconds=60),
                source_signal=CapacitySignalSource.PROVIDER_READ_ONLY_CAPACITY,
                account_id=account,
                model="openrouter/minimax/minimax-m4",
                quota_scope="openrouter_api_key_effective_budget",
                available_budget_usd=Decimal("1.62"),
                prompt_price_per_token=Decimal("0.0000008"),
                output_price_per_token=Decimal("0.0000031"),
                additional_cost_per_request=Decimal("0"),
                pricing_source="openrouter_catalog_api",
            )

        monkeypatch.setattr(
            "minime.adapters.provider_adapter.OpenRouterProviderAdapter.read_capacity_observation",
            _simulated_read_only_obs,
        )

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

        dispatched_budgets: list[object] = []

        async def _simulated_agent_run(worktree_path, prompt_context, **kwargs):
            dispatched_budgets.append(kwargs.get("stage_budget"))
            return AgentExecutionResult(
                exit_code=0,
                timed_out=False,
                stdout=["READY_TO_PROPOSE"],
                stderr=[],
                duration_ms=5,
            )

        with Session() as coord_session:
            coord_uow = PostgresPersistenceUnitOfWork(coord_session)
            wt_manager = WorktreeManager(repo_dir, uow=coord_uow)
            wt_manager.create_request_worktree = AsyncMock(
                return_value=WorktreeInfo(
                    path=repo_dir,
                    branch_name="request-254-footer-svg",
                    base_sha="main",
                )
            )
            agent_runner = CliAgentRunner()
            agent_runner.run = AsyncMock(side_effect=_simulated_agent_run)
            coordinator = NativeOrchestrationCoordinator(
                uow_factory=lambda: coord_uow,
                github_adapter=github_mock,
                worktree_manager=wt_manager,
                agent_runner=agent_runner,
            )
            coordinator._run_propose = AsyncMock(
                return_value={"status": "PAUSED", "message": "stop_after_explore"}
            )

            # 1. Without recovery authorization, must pause with 0 provider calls, 0 Jobs, 0 reservations.
            unauth_result = await coordinator.execute_project_request(
                project_id,
                thinker_provider="opencode",
                implementer_provider="opencode",
                reviewer_provider="deepseek",
            )
            assert unauth_result.status == "PAUSED"
            assert len(dispatched_budgets) == 0
            assert len(coord_uow.jobs.list_by_project(project_id)) == 0

            # 2. Authorize recovery via supported mechanism and dispatch Explore to READY_TO_PROPOSE.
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

            first_result = await coordinator.execute_project_request(
                project_id,
                explore_recovery_authorization_id=recovery_auth_id,
                thinker_provider="opencode",
                implementer_provider="opencode",
                reviewer_provider="deepseek",
            )
            assert first_result.message != "OPENCODE_STAGE_RUN_JOB_BINDING_MISSING"
            assert len(dispatched_budgets) == 1, f"paused early: {first_result}"
            assert dispatched_budgets[0] is not None
            assert dispatched_budgets[0].wire_model == "openrouter/minimax/minimax-m4"
            assert dispatched_budgets[0].upstream_model == "minimax/minimax-m4"

        with Session() as verify_session:
            verify_uow = PostgresPersistenceUnitOfWork(verify_session)
            persisted_run = verify_uow.orchestration_runs.get_by_id(run_id)
            assert persisted_run is not None
            assert persisted_run.active_job_id is not None
            assert persisted_run.current_stage == OrchestrationStage.PROPOSING
            assert (persisted_run.stop_details or {}).get("explore_attempt", {}).get(
                "status"
            ) == "COMPLETE"
            bound_job_id = persisted_run.active_job_id
            jobs = verify_uow.jobs.list_by_project(project_id)
            assert len(jobs) == 1
            assert jobs[0].job_id == bound_job_id
            reservation = verify_uow.budget_reservations.get_by_idempotency_key(
                f"opencode-stage:{run_id}:EXPLORE:thinking"
            )
            assert reservation is not None
            assert reservation.job_id == bound_job_id
            reservation_id = reservation.reservation_id

        # 3. Repeating without a new authorization must reuse the same binding,
        # must not duplicate Job or BudgetReservation, and must not re-run OpenCode.
        with Session() as retry_session:
            retry_uow = PostgresPersistenceUnitOfWork(retry_session)
            wt_manager_retry = WorktreeManager(repo_dir, uow=retry_uow)
            wt_manager_retry.create_request_worktree = AsyncMock(
                return_value=WorktreeInfo(
                    path=repo_dir,
                    branch_name="request-254-footer-svg",
                    base_sha="main",
                )
            )
            agent_runner_retry = CliAgentRunner()
            agent_runner_retry.run = AsyncMock(side_effect=_simulated_agent_run)
            retry_coordinator = NativeOrchestrationCoordinator(
                uow_factory=lambda: retry_uow,
                github_adapter=github_mock,
                worktree_manager=wt_manager_retry,
                agent_runner=agent_runner_retry,
            )
            retry_coordinator._run_propose = AsyncMock(
                return_value={"status": "PAUSED", "message": "stop_after_explore"}
            )

            await retry_coordinator.execute_project_request(
                project_id,
                thinker_provider="opencode",
                implementer_provider="opencode",
                reviewer_provider="deepseek",
            )
            assert len(dispatched_budgets) == 1, f"paused early: {first_result}"

        with Session() as final_session:
            final_uow = PostgresPersistenceUnitOfWork(final_session)
            final_run = final_uow.orchestration_runs.get_by_id(run_id)
            assert final_run is not None
            assert final_run.active_job_id == bound_job_id
            assert len(final_uow.jobs.list_by_project(project_id)) == 1
            final_res = final_uow.budget_reservations.get_by_idempotency_key(
                f"opencode-stage:{run_id}:EXPLORE:thinking"
            )
            assert final_res is not None
            assert final_res.reservation_id == reservation_id
    finally:
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


def test_ensure_native_stage_job_binding_reuses_valid_binding_across_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, prior_attempt_id = (str(uuid4()) for _ in range(3))
    api_key = "simulated-openrouter-key"
    account = hashlib.sha256(api_key.encode()).hexdigest()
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

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Binding Reuse",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "provider_id": "openrouter",
                            "model_id": "openrouter/minimax/minimax-m4",
                        }
                    },
                )
            )
            uow.flush()
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity="openrouter/minimax/minimax-m4",
                    routed_model_identity="openrouter/minimax/minimax-m4",
                    prompt_price_per_token=Decimal("0.0000008"),
                    output_price_per_token=Decimal("0.0000031"),
                    additional_cost_per_request=Decimal("0"),
                    source="openrouter_catalog_api",
                    provider="openrouter",
                    account_fingerprint=account,
                    billing_origin="openrouter",
                )
            )
            now = datetime.now(UTC)
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="request-254-footer-svg",
                    payload={
                        "provider": "openrouter",
                        "model": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": "provider_read_only_capacity",
                        "source_invocation_id": "simulated-probe",
                        "quota_scope": "openrouter_api_key_effective_budget",
                        "available_budget_usd": "1.6221446709999991",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=60)).isoformat(),
                    },
                    timestamp=now,
                )
            )
            run = OrchestrationRun(
                run_id=run_id,
                project_id=project_id,
                change_name="request-254-footer-svg",
                base_sha="main",
                current_stage=OrchestrationStage.EXPLORING,
                resumable_stage=OrchestrationStage.EXPLORING,
                active_job_id=None,
                is_active=True,
            )
            uow.orchestration_runs.save(run)
            uow.flush()
            uow.commit()

            ctx1, err1 = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
                uow, run, role="thinking", stage="EXPLORE"
            )
            assert err1 is None
            assert ctx1 is not None
            assert ctx1.budget.max_cost_usd is None

            reloaded_run = uow.orchestration_runs.get_by_id(run_id)
            assert reloaded_run is not None
            assert reloaded_run.active_job_id is not None

            ctx2, err2 = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
                uow, reloaded_run, role="thinking", stage="EXPLORE"
            )
            assert err2 is None
            assert ctx2 is not None
            assert ctx2.budget.reservation_id == ctx1.budget.reservation_id
            assert len(uow.jobs.list_by_project(project_id)) == 1
    finally:
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


def test_opencode_budget_reuses_legacy_half_up_numeric_reservation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, job_id = (str(uuid4()) for _ in range(3))
    api_key = "simulated-openrouter-key"
    account = hashlib.sha256(api_key.encode()).hexdigest()
    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)

    raw_budget = "1.6221446709999991"

    app_config = AppConfig(
        projects={
            project_id: ProjectConfig(
                repository="Pilopia/multiplo",
                opencode=OpenCodeCapabilityConfig(
                    enabled=True,
                    provider="openrouter",
                    model="openrouter/minimax/minimax-m4",
                    api_key_env="OPENROUTER_API_KEY",
                    roles=["thinking"],
                    stage_max_cost_usd=Decimal(raw_budget),
                ),
            )
        },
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

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Legacy Half-Up",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "provider_id": "openrouter",
                            "model_id": "openrouter/minimax/minimax-m4",
                        }
                    },
                )
            )
            uow.flush()
            uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name="request-254-footer-svg",
                    implementer_role="thinking",
                )
            )
            uow.flush()
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity="openrouter/minimax/minimax-m4",
                    routed_model_identity="openrouter/minimax/minimax-m4",
                    prompt_price_per_token=Decimal("0.0000008"),
                    output_price_per_token=Decimal("0.0000031"),
                    additional_cost_per_request=Decimal("0"),
                    source="openrouter_catalog_api",
                    provider="openrouter",
                    account_fingerprint=account,
                    billing_origin="openrouter",
                )
            )
            now = datetime.now(UTC)
            raw_budget = "1.6221446709999991"
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="request-254-footer-svg",
                    payload={
                        "provider": "openrouter",
                        "model": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": "provider_read_only_capacity",
                        "source_invocation_id": "simulated-probe",
                        "quota_scope": "openrouter_api_key_effective_budget",
                        "available_budget_usd": raw_budget,
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=60)).isoformat(),
                    },
                    timestamp=now,
                )
            )
            run = OrchestrationRun(
                run_id=run_id,
                project_id=project_id,
                change_name="request-254-footer-svg",
                base_sha="main",
                current_stage=OrchestrationStage.EXPLORING,
                resumable_stage=OrchestrationStage.EXPLORING,
                active_job_id=job_id,
                is_active=True,
            )
            uow.orchestration_runs.save(run)
            uow.flush()
            raw_auth_id = hashlib.sha256(
                f"{project_id}:{run_id}:EXPLORE:thinking:openrouter:{account}:"
                f"openrouter/minimax/minimax-m4:{Decimal(raw_budget)}:None:None:None".encode()
            ).hexdigest()
            idem = f"opencode-stage:{run_id}:EXPLORE:thinking"
            legacy_res = BudgetReservation(
                project_id=project_id,
                job_id=job_id,
                run_id=run_id,
                change_id="request-254-footer-svg",
                role="thinking",
                canonical_model_identity="openrouter/minimax/minimax-m4",
                reserved_amount_usd=Decimal(raw_budget),
                status="RESERVED",
                pricing_snapshot_id=snapshot_id,
                correlation_id=idem,
                provider="openrouter",
                account_fingerprint=account,
                stage="EXPLORE",
                billing_origin="openrouter",
                authorization_id=raw_auth_id,
                idempotency_key=idem,
            )
            uow.budget_reservations.save(legacy_res)
            uow.commit()

        with Session() as reopen_session:
            reopen_uow = PostgresPersistenceUnitOfWork(reopen_session)
            reopen_run = reopen_uow.orchestration_runs.get_by_id(run_id)
            assert reopen_run is not None
            ctx, err = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
                reopen_uow, reopen_run, role="thinking", stage="EXPLORE"
            )
            assert err is None
            assert ctx is not None
            assert ctx.budget.reservation_id == legacy_res.reservation_id
            allowed = ctx.durable_reserver(
                input_tokens=10,
                output_tokens=5,
                amount_usd=Decimal("0.000024"),
            )
            assert allowed is not None
            assert allowed[0] is True
    finally:
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="MINIME_TEST_DATABASE_URL is not configured")
def test_opencode_budget_migrates_prechange_informational_reservation_without_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An existing pre-change reservation (with informational USD cap) resumes cleanly when uncapped."""
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, job_id = (str(uuid4()) for _ in range(3))
    api_key = "simulated-openrouter-key"
    account = hashlib.sha256(api_key.encode()).hexdigest()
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

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Pre-Change Reservation",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "provider_id": "openrouter",
                            "model_id": "openrouter/minimax/minimax-m4",
                        }
                    },
                )
            )
            uow.flush()
            uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name="request-254-footer-svg",
                    implementer_role="thinking",
                )
            )
            uow.flush()
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity="openrouter/minimax/minimax-m4",
                    routed_model_identity="openrouter/minimax/minimax-m4",
                    prompt_price_per_token=Decimal("0.0000008"),
                    output_price_per_token=Decimal("0.0000031"),
                    additional_cost_per_request=Decimal("0"),
                    source="openrouter_catalog_api",
                    provider="openrouter",
                    account_fingerprint=account,
                    billing_origin="openrouter",
                )
            )
            now = datetime.now(UTC)
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="request-254-footer-svg",
                    payload={
                        "provider": "openrouter",
                        "model": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": "provider_read_only_capacity",
                        "source_invocation_id": "simulated-probe",
                        "quota_scope": "openrouter_account_credits",
                        "available_budget_usd": "16.58",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=60)).isoformat(),
                    },
                    timestamp=now,
                )
            )
            run = OrchestrationRun(
                run_id=run_id,
                project_id=project_id,
                change_name="request-254-footer-svg",
                base_sha="main",
                current_stage=OrchestrationStage.EXPLORING,
                resumable_stage=OrchestrationStage.EXPLORING,
                active_job_id=job_id,
                is_active=True,
            )
            uow.orchestration_runs.save(run)
            uow.flush()
            legacy_cap = Decimal("1.622145")
            legacy_auth_id = hashlib.sha256(
                f"{project_id}:{run_id}:EXPLORE:thinking:openrouter:{account}:"
                f"openrouter/minimax/minimax-m4:{legacy_cap}:None:None:None".encode()
            ).hexdigest()
            idem = f"opencode-stage:{run_id}:EXPLORE:thinking"
            prechange_res = BudgetReservation(
                project_id=project_id,
                job_id=job_id,
                run_id=run_id,
                change_id="request-254-footer-svg",
                role="thinking",
                canonical_model_identity="openrouter/minimax/minimax-m4",
                reserved_amount_usd=legacy_cap,
                consumed_requests=1,
                consumed_input_tokens=1200,
                consumed_output_tokens=300,
                consumed_amount_usd=Decimal("0.044000"),
                status="RESERVED",
                pricing_snapshot_id=snapshot_id,
                correlation_id=idem,
                provider="openrouter",
                account_fingerprint=account,
                stage="EXPLORE",
                billing_origin="openrouter",
                authorization_id=legacy_auth_id,
                idempotency_key=idem,
            )
            uow.budget_reservations.save(prechange_res)
            uow.commit()

        with Session() as reopen_session:
            reopen_uow = PostgresPersistenceUnitOfWork(reopen_session)
            reopen_run = reopen_uow.orchestration_runs.get_by_id(run_id)
            assert reopen_run is not None
            ctx, err = NativeOrchestrationCoordinator._resolve_opencode_stage_budget(
                reopen_uow, reopen_run, role="thinking", stage="EXPLORE"
            )
            assert err is None
            assert ctx is not None
            assert ctx.budget.reservation_id == prechange_res.reservation_id
            assert ctx.budget.max_cost_usd is None
            allowed = ctx.durable_reserver(
                input_tokens=100_000,
                output_tokens=50_000,
                amount_usd=Decimal("2.500000"),
            )
            assert allowed is not None
            assert allowed[0] is True
            assert allowed[2] == 2

            persisted = reopen_uow.budget_reservations.get_by_idempotency_key(idem)
            assert persisted is not None
            assert persisted.reservation_id == prechange_res.reservation_id
            assert persisted.reserved_amount_usd == Decimal("0")
            assert persisted.consumed_requests == 2
            assert persisted.consumed_amount_usd == Decimal("2.544000")
    finally:
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


@pytest.mark.asyncio
@pytest.mark.skipif(not DATABASE_URL, reason="MINIME_TEST_DATABASE_URL is not configured")
async def test_postgres_explore_human_authorization_persists_gate_without_propose_and_resumes_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real Postgres 17: Explore terminal JSON with requires_human_authorization=true persists HUMAN_REQUIRED, blocks Propose, and resumes cleanly."""
    from types import SimpleNamespace

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, job_id = (str(uuid4()) for _ in range(3))
    api_key = "simulated-openrouter-key"
    account = hashlib.sha256(api_key.encode()).hexdigest()
    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo_dir, check=True, capture_output=True)
    (repo_dir / "README.md").write_text("hi\n")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)
    base_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo_dir, check=True, capture_output=True, text=True
    ).stdout.strip()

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
    monkeypatch.setattr(
        "minime.services.provider_health_service.ProviderHealthService.refresh_capacity_from_read_only_source",
        AsyncMock(return_value=True),
    )

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Explore Gate",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "provider_id": "openrouter",
                            "model_id": "openrouter/minimax/minimax-m4",
                        }
                    },
                )
            )
            uow.flush()
            uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name="req-254-footer-svg",
                    implementer_role="thinking",
                )
            )
            uow.flush()
            uow.project_managed_repository_bindings.save(
                ProjectManagedRepositoryBinding(
                    project_id=project_id,
                    canonical_repository_identity="github.com/pilopia/multiplo",
                    managed_repository_root=str(repo_dir),
                    worktree_parent_dir=str(tmp_path / "worktrees"),
                )
            )
            uow.flush()
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity="openrouter/minimax/minimax-m4",
                    routed_model_identity="openrouter/minimax/minimax-m4",
                    prompt_price_per_token=Decimal("0.0000008"),
                    output_price_per_token=Decimal("0.0000031"),
                    additional_cost_per_request=Decimal("0"),
                    source="openrouter_catalog_api",
                    provider="openrouter",
                    account_fingerprint=account,
                    billing_origin="openrouter",
                )
            )
            now = datetime.now(UTC)
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="req-254-footer-svg",
                    payload={
                        "provider": "openrouter",
                        "model": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": "provider_read_only_capacity",
                        "source_invocation_id": "simulated-probe",
                        "quota_scope": "openrouter_account_credits",
                        "available_budget_usd": "16.58",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=60)).isoformat(),
                    },
                    timestamp=now,
                )
            )
            run = OrchestrationRun(
                run_id=run_id,
                project_id=project_id,
                change_name="req-254-footer-svg",
                base_sha=base_sha,
                current_stage=OrchestrationStage.PREPARING_EXECUTION,
                resumable_stage=OrchestrationStage.PREPARING_EXECUTION,
                active_job_id=job_id,
                is_active=True,
                stop_details={
                    "issue_number": 254,
                    "issue_title": "[Pilopia] SVG",
                    "request_normalization": {
                        "issue_number": 254,
                        "already_normalized": True,
                        "normalized_body": "**En pausa (`disabled`).**",
                    },
                },
            )
            uow.orchestration_runs.save(run)
            uow.commit()

        explore_output = (
            "## Explore findings\n\n"
            "```json\n"
            '{"question":"Issue #254 is marked disabled. Lift pause?","question_es":"¿Levantar pausa?",'
            '"options":[],"options_es":[],"recommended_answer":"Keep paused","recommended_answer_es":"Mantener en pausa",'
            '"deterministic":false,"requires_human_authorization":true,"requires_free_text":true}\n'
            "```\n"
        )
        propose_output = "COMPLETE\n"
        dispatched_ops: list[str] = []

        class _FakeRunner:
            def resolve_workflow(self, *, operation, **_kw):
                return SimpleNamespace(
                    workflow_path=str(repo_dir / "SKILL.md"),
                    workflow_sha256="wf-sha",
                    dispatch_command=f"opencode run --{operation}",
                )

            async def run(self, **kwargs):
                cmd = kwargs["workflow"].dispatch_command
                op = cmd.split("--")[-1]
                dispatched_ops.append(op)
                if op == "explore":
                    return SimpleNamespace(
                        exit_code=0,
                        stdout=explore_output,
                        stderr="",
                        response_output=explore_output,
                        final_response_status="COMPLETE",
                        final_response_source="stdout",
                        workflow=SimpleNamespace(workflow_sha256="wf-sha"),
                        duration_ms=40,
                        timed_out=False,
                        preflight_error=None,
                    )
                return SimpleNamespace(
                    exit_code=0,
                    stdout=propose_output,
                    stderr="",
                    response_output=propose_output,
                    final_response_status="COMPLETE",
                    final_response_source="stdout",
                    workflow=SimpleNamespace(workflow_sha256="wf-sha"),
                    duration_ms=40,
                    timed_out=False,
                    preflight_error=None,
                )

        class _FakeWorktreeManager:
            async def create_request_worktree(self, **_kw):
                return SimpleNamespace(
                    path=repo_dir,
                    worktree_path=repo_dir,
                    branch_name="req-254-footer-svg",
                    base_sha=base_sha,
                )

            def prepare_worktree(self, **_kw):
                return repo_dir

            def current_head(self, _wt):
                return base_sha

        class _FakeTicketAdapter:
            def get_issue(self, _num):
                return SimpleNamespace(number=254, title="[Pilopia] SVG", body="**En pausa (`disabled`).**", state="open")

        with Session() as s1:
            uow1 = PostgresPersistenceUnitOfWork(s1)
            coord1 = NativeOrchestrationCoordinator(
                uow_factory=lambda: uow1,
                github_adapter=None,
                worktree_manager=_FakeWorktreeManager(),
                agent_runner=_FakeRunner(),
                ticket_adapter=_FakeTicketAdapter(),
            )
            res1 = await coord1.execute_project_request(
                project_id,
                thinker_provider="opencode",
                implementer_provider="opencode",
                reviewer_provider="opencode",
                target_run_id=run_id,
            )
            assert res1.status == "HUMAN_REQUIRED", res1.message
            assert res1.current_stage == OrchestrationStage.EXPLORING
            assert res1.human_payload is not None
            assert res1.human_payload["question"] == "Issue #254 is marked disabled. Lift pause?"
            assert dispatched_ops == ["explore"]

        with Session() as check_s:
            persisted = PostgresPersistenceUnitOfWork(check_s).orchestration_runs.get_by_id(run_id)
            assert persisted is not None
            assert persisted.current_stage == OrchestrationStage.EXPLORING
            assert persisted.human_gate == "NEEDS_HUMAN"
            assert persisted.stop_details["explore_checkpoint"]["status"] == "HUMAN_REQUIRED"
            assert persisted.stop_details["human_payload"]["question"] == "Issue #254 is marked disabled. Lift pause?"
    finally:
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


@pytest.mark.asyncio
@pytest.mark.skipif(not DATABASE_URL, reason="MINIME_TEST_DATABASE_URL is not configured")
async def test_postgres_doc_closing_budget_preflight_failure_leaves_no_orphan_claim_and_retries_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real Postgres 17: DOC_CLOSING budget preflight error fails before claiming so no orphan claim exists and retry succeeds."""
    from types import SimpleNamespace

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, job_id = (str(uuid4()) for _ in range(3))
    api_key = "simulated-openrouter-key"
    account = hashlib.sha256(api_key.encode()).hexdigest()
    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)

    doc_dir = tmp_path / "doc"
    doc_dir.mkdir()
    subprocess.run(["git", "init"], cwd=doc_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=doc_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=doc_dir, check=True, capture_output=True)
    (doc_dir / "README.md").write_text("hi\n")
    active_change_dir = doc_dir / "openspec" / "changes" / "req-254-footer-svg"
    (active_change_dir / "specs" / "footer").mkdir(parents=True, exist_ok=True)
    (active_change_dir / "proposal.md").write_text("# Proposal\n")
    (active_change_dir / "design.md").write_text("# Design\n")
    (active_change_dir / "tasks.md").write_text("- [x] 1. Done\n")
    (active_change_dir / "specs" / "footer" / "spec.md").write_text(
        "## ADDED Requirements\n### Requirement: Footer SVG\n#### Scenario: Official SVG\n- THEN official SVG\n"
    )
    main_spec_dir = doc_dir / "openspec" / "specs" / "footer"
    main_spec_dir.mkdir(parents=True, exist_ok=True)
    (main_spec_dir / "spec.md").write_text("# Main Footer Spec\n")
    subprocess.run(["git", "add", "."], cwd=doc_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=doc_dir, check=True, capture_output=True)
    base_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=doc_dir, check=True, capture_output=True, text=True
    ).stdout.strip()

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
    monkeypatch.setattr(
        "minime.services.provider_health_service.ProviderHealthService.refresh_capacity_from_read_only_source",
        AsyncMock(return_value=False),
    )

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo DocClosing",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "provider_id": "openrouter",
                            "model_id": "openrouter/minimax/minimax-m4",
                        }
                    },
                )
            )
            uow.flush()
            uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name="req-254-footer-svg",
                    implementer_role="thinking",
                )
            )
            uow.flush()
            uow.project_managed_repository_bindings.save(
                ProjectManagedRepositoryBinding(
                    project_id=project_id,
                    canonical_repository_identity="github.com/pilopia/multiplo",
                    managed_repository_root=str(doc_dir),
                    worktree_parent_dir=str(tmp_path / "worktrees"),
                )
            )
            uow.flush()
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity="openrouter/minimax/minimax-m4",
                    routed_model_identity="openrouter/minimax/minimax-m4",
                    prompt_price_per_token=Decimal("0.0000008"),
                    output_price_per_token=Decimal("0.0000031"),
                    additional_cost_per_request=Decimal("0"),
                    source="openrouter_catalog_api",
                    provider="openrouter",
                    account_fingerprint=account,
                    billing_origin="openrouter",
                )
            )
            run = OrchestrationRun(
                run_id=run_id,
                project_id=project_id,
                change_name="req-254-footer-svg",
                base_sha=base_sha,
                current_stage=OrchestrationStage.DOC_CLOSING,
                resumable_stage=OrchestrationStage.DOC_CLOSING,
                active_job_id=job_id,
                is_active=True,
            )
            uow.orchestration_runs.save(run)
            uow.commit()

        class _DocRunner:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def resolve_workflow(self, *, operation, **_kw):
                return SimpleNamespace(
                    workflow_path=str(doc_dir / "SKILL.md"),
                    workflow_sha256="wf-sha",
                    dispatch_command=f"opencode run --{operation}",
                )

            async def run(self, **kwargs):
                cmd = kwargs["workflow"].dispatch_command
                self.calls.append(cmd)
                if cmd.endswith("--sync"):
                    (doc_dir / "openspec" / "specs" / "footer" / "spec.md").write_text(
                        "# Main Footer Spec\n### Requirement: Footer SVG\n#### Scenario: Official SVG\n- THEN official SVG\n"
                    )
                if cmd.endswith("--archive"):
                    import shutil

                    arch_root = doc_dir / "openspec" / "changes" / "archive"
                    arch_root.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(active_change_dir), str(arch_root / "2026-12-20-req-254-footer-svg"))
                return SimpleNamespace(
                    exit_code=0,
                    stdout="COMPLETE\n",
                    stderr="",
                    response_output="COMPLETE\n",
                    final_response_status="COMPLETE",
                    final_response_source="stdout",
                    workflow=SimpleNamespace(workflow_sha256="wf-sha"),
                    duration_ms=20,
                    timed_out=False,
                    preflight_error=None,
                )

        class _FakeOpenSpec:
            def is_change_present(self, _name, _path):
                return True

            def is_archived(self, _name, _path):
                return True

        runner = _DocRunner()
        with Session() as s1:
            uow1 = PostgresPersistenceUnitOfWork(s1)
            run1 = uow1.orchestration_runs.get_by_id(run_id)
            coord1 = NativeOrchestrationCoordinator(
                uow_factory=lambda: uow1,
                github_adapter=None,
                worktree_manager=SimpleNamespace(),
                agent_runner=runner,
                openspec_adapter=_FakeOpenSpec(),
            )
            with pytest.raises(RuntimeError, match="OPENCODE_MODEL_CAPACITY_EVIDENCE_MISSING_OR_STALE"):
                await coord1._run_sync_and_archive(
                    doc_dir,
                    "opencode",
                    "req-254-footer-svg",
                    project_id=project_id,
                    uow=uow1,
                    run=run1,
                )

        assert runner.calls == []
        with engine.connect() as conn:
            claims_count = conn.execute(
                text("select count(*) from recovery_claims where claim_key like :prefix"),
                {"prefix": f"stage-invocation:{run_id}:%"},
            ).scalar_one()
            events_count = conn.execute(
                text("select count(*) from orchestration_stage_events where run_id = :id"),
                {"id": run_id},
            ).scalar_one()
        assert claims_count == 0
        assert events_count == 0

        # Now add valid capacity evidence and verify retry succeeds without duplicate.
        with Session() as s2:
            uow2 = PostgresPersistenceUnitOfWork(s2)
            now = datetime.now(UTC)
            uow2.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="req-254-footer-svg",
                    payload={
                        "provider": "openrouter",
                        "model": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": "provider_read_only_capacity",
                        "source_invocation_id": "simulated-probe",
                        "quota_scope": "openrouter_account_credits",
                        "available_budget_usd": "16.58",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=60)).isoformat(),
                    },
                    timestamp=now,
                )
            )
            uow2.commit()
            run2 = uow2.orchestration_runs.get_by_id(run_id)
            coord2 = NativeOrchestrationCoordinator(
                uow_factory=lambda: uow2,
                github_adapter=None,
                worktree_manager=SimpleNamespace(),
                agent_runner=runner,
                openspec_adapter=_FakeOpenSpec(),
            )
            ok = await coord2._run_sync_and_archive(
                doc_dir,
                "opencode",
                "req-254-footer-svg",
                project_id=project_id,
                uow=uow2,
                run=run2,
            )
            assert ok is True, f"calls={runner.calls}"
            assert len(runner.calls) == 2
    finally:
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="MINIME_TEST_DATABASE_URL is not configured")
@pytest.mark.asyncio
async def test_postgres_idempotent_usage_settlement_and_chart_breakdown(
    tmp_path: Path, monkeypatch
) -> None:
    """Real Postgres 17: simulated provider -> gateway -> adapter -> coordinator settlement -> budget API (idempotent)."""
    import json
    import shutil
    import tempfile
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from types import SimpleNamespace

    import httpx

    from minime.api.app import get_budget_usage
    from minime.services.agent_confinement import AgentProcessResult
    from minime.services.opencode_adapter import OpenCodeAdapter, OpenCodeRequest
    from minime.services.opencode_budget import OpenCodeStageBudget
    from minime.services.stage_eligibility import StageEligibilityResult, StageExecutionIdentity

    provider_calls = {"count": 0}

    class _SimulatedProvider(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_POST(self):
            _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            provider_calls["count"] += 1
            body = json.dumps(
                {
                    "id": f"gen-pg-settlement-{provider_calls['count']}",
                    "model": "minimax/minimax-m4",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": "COMPLETE"}}],
                    "usage": {
                        "prompt_tokens": 300,
                        "completion_tokens": 70,
                        "total_tokens": 370,
                        "cost": 0.0035,
                    },
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), _SimulatedProvider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
    (repo / "README.md").write_text("hi\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    skill_dir = repo / ".agents" / "skills" / "openspec-explore"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Explore\n")

    true_bin = shutil.which("true") or "/usr/bin/true"
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: true_bin)

    class _GatewayDispatchConfinement:
        def __init__(self, **_kwargs):
            pass

        async def run_confined_async_subprocess(self, command, **kwargs):
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"1.19.5\n", stderr=b"")
            gw_dir = Path(tempfile.mkdtemp(dir="/tmp", prefix="mm-gw-"))
            runtime_state = SimpleNamespace(
                host_root=gw_dir,
                sandbox_root=str(gw_dir),
                environment={},
            )
            cb = kwargs.get("runtime_state_callback")
            cleanup = await cb(runtime_state)
            try:
                socket_path = gw_dir / "budget-gateway.sock"
                transport = httpx.AsyncHTTPTransport(uds=str(socket_path))
                async with httpx.AsyncClient(transport=transport) as client:
                    resp = await client.post(
                        "http://localhost/v1/chat/completions",
                        json={"model": "openrouter/minimax/minimax-m4", "max_tokens": 100, "messages": [{"role": "user", "content": "hi"}]},
                    )
                    assert resp.status_code == 200, resp.text
            finally:
                await cleanup()
                shutil.rmtree(gw_dir, ignore_errors=True)
            return AgentProcessResult(returncode=0, stdout=b"COMPLETE\n", stderr=b"")

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, job_id = (str(uuid4()) for _ in range(3))
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        adapter = OpenCodeAdapter(
            OpenCodeCapabilityConfig(
                enabled=True,
                executable=true_bin,
                provider="openrouter",
                model="openrouter/minimax/minimax-m4",
                roles=["thinking"],
            ),
            project_id=project_id,
            managed_worktree_path=repo,
            confinement_factory=_GatewayDispatchConfinement,
        )
        stage_budget = OpenCodeStageBudget(
            reservation_id=f"res-{run_id}",
            canonical_model="openrouter/minimax/minimax-m4",
            max_requests=None,
            max_input_tokens=None,
            max_output_tokens=None,
            max_cost_usd=None,
            prompt_price_per_token=Decimal("0.0000008"),
            output_price_per_token=Decimal("0.0000031"),
            wire_model="openrouter/minimax/minimax-m4",
            upstream_model="minimax/minimax-m4",
        )
        identity = StageExecutionIdentity(
            role="thinking",
            harness="opencode",
            billing_provider="openrouter",
            billing_account="test-account",
            canonical_model="openrouter/minimax/minimax-m4",
            quota_scope="test-account:openrouter/minimax/minimax-m4",
        )

        def _reserve_request(*, input_tokens: int, output_tokens: int, amount_usd: Decimal):
            return (True, "RESERVED_BEFORE_SEND", 1, input_tokens, output_tokens, amount_usd)

        def _build_request() -> OpenCodeRequest:
            return OpenCodeRequest(
                project_id=project_id,
                role="thinking",
                operation="explore",
                worktree_path=repo,
                candidate_sha=sha,
                prompt="explore",
                run_id=run_id,
                attempt_id=None,
                provider_base_url=f"http://127.0.0.1:{server.server_port}/v1",
                allow_insecure_local_provider=True,
                stage_budget=stage_budget,
                stage_eligibility=StageEligibilityResult(
                    eligible=True,
                    reason=None,
                    identity=identity,
                    capacity_observed_at=datetime.now(UTC),
                    budget_reservation_id=stage_budget.reservation_id,
                ),
                durable_budget_reserver=_reserve_request,
            )

        outcome = await adapter.dispatch(_build_request())
        second_outcome = await adapter.dispatch(_build_request())
        assert outcome.accepted is True, outcome.evidence.failure_reason
        assert second_outcome.accepted is True, second_outcome.evidence.failure_reason
        assert outcome.evidence.observed_cost_usd == Decimal("0.0035")
        assert outcome.evidence.usage_identity != second_outcome.evidence.usage_identity

        def _exec_result(ev) -> AgentExecutionResult:
            return AgentExecutionResult(
                exit_code=0,
                timed_out=False,
                stdout=list(ev.stdout),
                stderr=list(ev.stderr),
                duration_ms=10,
                provider_used="openrouter",
                model_used="openrouter/minimax/minimax-m4",
                observed_cost_usd=ev.observed_cost_usd,
                usage_identity=ev.usage_identity,
                observed_at=ev.observed_at,
                cost_source=ev.cost_source,
                cost_model=ev.cost_model,
                cost_provider=ev.cost_provider,
                prompt_tokens=ev.input_tokens,
                completion_tokens=ev.output_tokens,
                total_tokens=ev.total_tokens,
            )

        execution_result = _exec_result(outcome.evidence)
        second_execution_result = _exec_result(second_outcome.evidence)

        coordinator = NativeOrchestrationCoordinator(
            uow_factory=MagicMock(),
            github_adapter=MagicMock(),
            worktree_manager=MagicMock(spec=WorktreeManager),
            agent_runner=MagicMock(spec=CliAgentRunner),
        )
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Ledger Chart",
                    repository="Pilopia/multiplo",
                )
            )
            uow.flush()
            uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name="req-254-footer-svg",
                    implementer_role="thinking",
                )
            )
            run = OrchestrationRun(
                run_id=run_id,
                project_id=project_id,
                issue_number=254,
                change_name="req-254-footer-svg",
                base_sha=sha,
                active_job_id=job_id,
                current_stage=OrchestrationStage.EXPLORING,
            )
            uow.orchestration_runs.save(run)
            uow.flush()

            first = coordinator._settle_stage_cost(
                uow, run, "EXPLORE", {"execution": execution_result}, role="thinking"
            )
            assert first["status"] == "SETTLED"
            second_call = coordinator._settle_stage_cost(
                uow, run, "EXPLORE", {"execution": second_execution_result}, role="thinking"
            )
            assert second_call["status"] == "SETTLED"
            assert second_call["entry_id"] != first["entry_id"]
            uow.commit()

        with Session() as retry_session:
            retry_uow = PostgresPersistenceUnitOfWork(retry_session)
            replay = coordinator._settle_stage_cost(
                retry_uow, run, "EXPLORE", {"execution": execution_result}, role="thinking"
            )
            assert replay["status"] == "SETTLED"
            assert replay["entry_id"] == first["entry_id"]
            retry_uow.commit()

        with Session() as read_session:
            read_uow = PostgresPersistenceUnitOfWork(read_session)
            payload = get_budget_usage(read_uow, project_id)
            assert len(payload["ledger"]) == 2
            ledger_row = payload["ledger"][0]
            assert ledger_row["provider"] == "openrouter"
            assert ledger_row["canonical_model_identity"] == "openrouter/minimax/minimax-m4"
            assert ledger_row["role"] == "thinking"
            assert ledger_row["change_id"] == "req-254-footer-svg"
            by_model = payload["token_usage_by_model"]
            assert "openrouter/minimax/minimax-m4" in by_model
            row = by_model["openrouter/minimax/minimax-m4"]
            assert row["prompt_tokens"] == 600
            assert row["completion_tokens"] == 140
            assert row["total_tokens"] == 740
            assert row["amount_usd"] == Decimal("0.007000")
            assert row["call_count"] == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        with engine.begin() as conn:
            conn.execute(text("delete from budget_ledger where project_id = :id"), {"id": project_id})
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="MINIME_TEST_DATABASE_URL is not configured")
@pytest.mark.asyncio
async def test_postgres_finish_stage_invocation_preserves_outcome_when_ledger_fails() -> None:
    """Ledger settlement failure must not turn a completed or HUMAN_REQUIRED invocation into FAILED."""
    from minime.services.orchestration_coordinator import RecoveryClaimContext, StageInvocation

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, job_id = (str(uuid4()) for _ in range(3))
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Ledger Resilience",
                    repository="Pilopia/multiplo",
                )
            )
            uow.flush()
            uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name="req-254-footer-svg",
                    implementer_role="thinking",
                )
            )
            run = OrchestrationRun(
                run_id=run_id,
                project_id=project_id,
                issue_number=254,
                change_name="req-254-footer-svg",
                base_sha="a" * 40,
                active_job_id=job_id,
                current_stage=OrchestrationStage.EXPLORING,
            )
            uow.orchestration_runs.save(run)
            uow.commit()

        coordinator = NativeOrchestrationCoordinator(
            uow_factory=MagicMock(),
            github_adapter=MagicMock(),
            worktree_manager=MagicMock(spec=WorktreeManager),
            agent_runner=MagicMock(spec=CliAgentRunner),
        )
        cost_evidence = {
            "amount_usd": Decimal("0.0021"),
            "usage_identity": f"usage:ledger-fail-{run_id}",
            "observed_at": datetime.now(UTC),
            "provider": "openrouter",
            "model": "openrouter/minimax/minimax-m4",
            "source": "opencode-response",
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
        }

        # Case A: ledger save raises -> HUMAN_REQUIRED outcome and claim release are preserved.
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            acquired = uow.claims.acquire_or_reacquire(
                claim_key=f"stage-invocation:{run_id}:EXPLORE:cand-a",
                owner_instance_id="test-instance",
                lease_seconds=60,
            )
            claim = RecoveryClaimContext(
                claim_key=acquired.claim_key,
                owner_instance_id=acquired.owner_instance_id,
                fence_token=acquired.fence_token,
                lease_expires_at=acquired.lease_expires_at,
            )
            uow.commit()
            invocation = StageInvocation(
                attempt_id=f"att-a-{uuid4().hex[:6]}",
                claim=claim,
                claim_key=claim.claim_key,
                candidate={"fingerprint": "cand-a"},
                recovery_count=0,
                started_monotonic=0.0,
            )
            coordinator._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_STARTED",
                {"attempt_id": invocation.attempt_id, "execution_role": "thinking"},
                commit=True,
            )
            uow.budget_ledger.save = MagicMock(side_effect=RuntimeError("ledger write error"))
            await coordinator._finish_stage_invocation(
                uow,
                run,
                invocation,
                "HUMAN_REQUIRED",
                {"status": "HUMAN_REQUIRED", "cost_evidence": cost_evidence},
            )
            events = [
                e for e in uow.orchestration_stage_events.list_by_run(run_id)
                if (e.evidence_references or {}).get("attempt_id") == invocation.attempt_id
                and e.event_type != "STAGE_INVOCATION_STARTED"
            ]
            assert len(events) == 1
            assert events[0].event_type == "STAGE_INVOCATION_HUMAN_REQUIRED"
            assert events[0].evidence_references["status"] == "HUMAN_REQUIRED"
            assert events[0].evidence_references["settlement"]["status"] == "UNSETTLED"
            assert events[0].evidence_references["settlement"]["reason"] == "ledger_commit_required"
            session.expire_all()
            assert uow.claims.get_by_key(claim.claim_key).released_at is not None

        # Case B: first commit fails while ledger row is pending -> COMPLETE outcome and claim release are preserved.
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            acquired = uow.claims.acquire_or_reacquire(
                claim_key=f"stage-invocation:{run_id}:EXPLORE:cand-b",
                owner_instance_id="test-instance",
                lease_seconds=60,
            )
            claim = RecoveryClaimContext(
                claim_key=acquired.claim_key,
                owner_instance_id=acquired.owner_instance_id,
                fence_token=acquired.fence_token,
                lease_expires_at=acquired.lease_expires_at,
            )
            uow.commit()
            invocation = StageInvocation(
                attempt_id=f"att-b-{uuid4().hex[:6]}",
                claim=claim,
                claim_key=claim.claim_key,
                candidate={"fingerprint": "cand-b"},
                recovery_count=0,
                started_monotonic=0.0,
            )
            coordinator._save_stage_invocation_event(
                uow,
                run,
                "STAGE_INVOCATION_STARTED",
                {"attempt_id": invocation.attempt_id, "execution_role": "thinking"},
                commit=True,
            )
            real_commit = uow.commit
            commit_calls = {"count": 0}

            def _fail_first_commit() -> None:
                commit_calls["count"] += 1
                if commit_calls["count"] == 1:
                    raise RuntimeError("ledger commit failure")
                real_commit()

            uow.commit = _fail_first_commit
            await coordinator._finish_stage_invocation(
                uow,
                run,
                invocation,
                "COMPLETE",
                {"status": "COMPLETE", "cost_evidence": cost_evidence},
            )
            assert commit_calls["count"] == 2
            events = [
                e for e in uow.orchestration_stage_events.list_by_run(run_id)
                if (e.evidence_references or {}).get("attempt_id") == invocation.attempt_id
                and e.event_type != "STAGE_INVOCATION_STARTED"
            ]
            assert len(events) == 1
            assert events[0].event_type == "STAGE_INVOCATION_COMPLETED"
            assert events[0].evidence_references["status"] == "COMPLETE"
            assert events[0].evidence_references["settlement"]["status"] == "UNSETTLED"
            assert events[0].evidence_references["settlement"]["reason"] == "ledger_commit_failed"
            session.expire_all()
            assert uow.claims.get_by_key(claim.claim_key).released_at is not None
            assert uow.budget_ledger.list_by_project(project_id) == []

        # Case C: claim superseded before rollback re-validation -> stale fence rejects terminal in both paths.
        for path_kind in ("ledger_commit_required", "ledger_commit_failed"):
            with Session() as session:
                uow = PostgresPersistenceUnitOfWork(session)
                acquired = uow.claims.acquire_or_reacquire(
                    claim_key=f"stage-invocation:{run_id}:EXPLORE:cand-{path_kind}",
                    owner_instance_id="test-instance",
                    lease_seconds=60,
                )
                claim = RecoveryClaimContext(
                    claim_key=acquired.claim_key,
                    owner_instance_id=acquired.owner_instance_id,
                    fence_token=acquired.fence_token,
                    lease_expires_at=acquired.lease_expires_at,
                )
                uow.commit()
                invocation = StageInvocation(
                    attempt_id=f"att-{path_kind}-{uuid4().hex[:6]}",
                    claim=claim,
                    claim_key=claim.claim_key,
                    candidate={"fingerprint": f"cand-{path_kind}"},
                    recovery_count=0,
                    started_monotonic=0.0,
                )
                coordinator._save_stage_invocation_event(
                    uow,
                    run,
                    "STAGE_INVOCATION_STARTED",
                    {"attempt_id": invocation.attempt_id, "execution_role": "thinking"},
                    commit=True,
                )
                real_validate = uow.claims.validate_cas
                validate_calls = {"count": 0}

                def _supersede_on_rollback(key, owner, fence, _real=real_validate, _calls=validate_calls):
                    _calls["count"] += 1
                    if _calls["count"] == 1:
                        return _real(key, owner, fence)
                    return False

                uow.claims.validate_cas = _supersede_on_rollback
                if path_kind == "ledger_commit_required":
                    uow.budget_ledger.save = MagicMock(side_effect=RuntimeError("ledger write error"))
                else:
                    real_commit = uow.commit
                    commit_calls = {"count": 0}

                    def _fail_first(_real=real_commit, _c=commit_calls):
                        _c["count"] += 1
                        if _c["count"] == 1:
                            raise RuntimeError("ledger commit failure")
                        _real()

                    uow.commit = _fail_first
                with pytest.raises(RuntimeError, match="stale fence"):
                    await coordinator._finish_stage_invocation(
                        uow,
                        run,
                        invocation,
                        "COMPLETE",
                        {"status": "COMPLETE", "cost_evidence": cost_evidence},
                    )
                terminal_events = [
                    e for e in uow.orchestration_stage_events.list_by_run(run_id)
                    if (e.evidence_references or {}).get("attempt_id") == invocation.attempt_id
                    and e.event_type != "STAGE_INVOCATION_STARTED"
                ]
                assert terminal_events == []
    finally:
        with engine.begin() as conn:
            conn.execute(text("delete from budget_ledger where project_id = :id"), {"id": project_id})
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="MINIME_TEST_DATABASE_URL is not configured")
@pytest.mark.asyncio
async def test_postgres_validate_and_verify_budget_and_cost_settlement(
    tmp_path: Path, monkeypatch
) -> None:
    """Real Postgres 17: VALIDATE and APPLY->VERIFY wire stage_budget/eligibility and settle cost automatically."""
    from minime.adapters.provider_adapter import get_provider_adapter
    from minime.api.app import get_budget_usage
    from minime.services.orchestration_coordinator import RecoveryClaimContext, StageInvocation

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, job_id = (str(uuid4()) for _ in range(3))
    api_key = "test-openrouter-key"
    account_fingerprint = hashlib.sha256(api_key.encode()).hexdigest()
    monkeypatch.setenv("TEST_OPENROUTER_API_KEY", api_key)
    app_config = AppConfig(
        providers={
            "openrouter": ProviderConfig(
                base_url="https://openrouter.ai/api/v1",
                api_key_env="TEST_OPENROUTER_API_KEY",
            )
        }
    )
    monkeypatch.setattr("minime.config.load_config", lambda: app_config)
    monkeypatch.setattr("minime.services.agent_runner.load_config", lambda: app_config)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=tmp_path, check=True)
    (tmp_path / "README.md").write_text("vv\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp_path, check=True)

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Validate Verify",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "model_id": "openrouter/minimax/minimax-m4",
                            "provider_id": "openrouter",
                            "harness_id": "opencode",
                            "route": "openrouter",
                        },
                        "execution": {
                            "agent_id": "opencode",
                            "model_id": "openrouter/minimax/minimax-m4",
                            "provider_id": "openrouter",
                            "harness_id": "opencode",
                            "route": "openrouter",
                        },
                    },
                )
            )
            uow.flush()
            uow.jobs.save(
                Job(
                    job_id=job_id,
                    project_id=project_id,
                    change_name="req-254-footer-svg",
                    implementer_role="thinking",
                )
            )
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity="openrouter/minimax/minimax-m4",
                    routed_model_identity="openrouter/minimax/minimax-m4",
                    prompt_price_per_token=Decimal("0.0000008"),
                    output_price_per_token=Decimal("0.0000031"),
                    source="operator_verified",
                    provider="openrouter",
                    account_fingerprint=account_fingerprint,
                    billing_origin="openrouter",
                )
            )
            now = datetime.now(UTC)
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="req-254-footer-svg",
                    payload={
                        "provider": "openrouter",
                        "model": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account_fingerprint,
                        "source_invocation_id": "cap-vv-1",
                        "quota_scope": "openrouter_api_key_effective_budget",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=45)).isoformat(),
                        "source": get_provider_adapter("openrouter", app_config).capacity_source_signal.value,
                        "ordinary_usage_allowed": True,
                        "available_budget_usd": "10.00",
                        "state": "AVAILABLE",
                    },
                    timestamp=now,
                )
            )
            run = OrchestrationRun(
                run_id=run_id,
                project_id=project_id,
                issue_number=254,
                change_name="req-254-footer-svg",
                base_sha="a" * 40,
                active_job_id=job_id,
                current_stage=OrchestrationStage.VALIDATING,
            )
            uow.orchestration_runs.save(run)
            uow.commit()

        runner = MagicMock(spec=CliAgentRunner)
        runner.resolve_workflow.return_value = MagicMock(dispatch_command="/openspec-verify")

        async def _fake_run(**kwargs):
            assert kwargs["stage_budget"] is not None
            assert kwargs["stage_eligibility"] is not None
            assert kwargs["durable_budget_reserver"] is not None
            if kwargs["role"] in {"thinker", "thinking"}:
                out_path = kwargs["output_last_message_path"]
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text('{"complexity":"low","evidence":"single svg change"}', encoding="utf-8")
                return AgentExecutionResult(
                    exit_code=0,
                    timed_out=False,
                    stdout=[],
                    stderr=[],
                    duration_ms=5,
                    final_response='{"complexity":"low","evidence":"single svg change"}',
                    final_response_status="COMPLETE",
                    final_response_source="structured_file",
                    provider_used="openrouter",
                    model_used="openrouter/minimax/minimax-m4",
                    observed_cost_usd=Decimal("0.0012"),
                    usage_identity=f"usage:validate-{run_id}",
                    observed_at=datetime.now(UTC),
                    cost_source="opencode-response",
                    cost_model="openrouter/minimax/minimax-m4",
                    cost_provider="openrouter",
                    prompt_tokens=100,
                    completion_tokens=20,
                    total_tokens=120,
                )
            out_path = kwargs["output_last_message_path"]
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text('{"verdict":"READY_TO_MERGE","summary":"ok","findings":[]}', encoding="utf-8")
            return AgentExecutionResult(
                exit_code=0,
                timed_out=False,
                stdout=[],
                stderr=[],
                duration_ms=5,
                final_response='{"verdict":"READY_TO_MERGE","summary":"ok","findings":[]}',
                final_response_status="COMPLETE",
                final_response_source="structured_file",
                provider_used="openrouter",
                model_used="openrouter/minimax/minimax-m4",
                observed_cost_usd=Decimal("0.0015"),
                usage_identity=f"usage:verify-{run_id}",
                observed_at=datetime.now(UTC),
                cost_source="opencode-response",
                cost_model="openrouter/minimax/minimax-m4",
                cost_provider="openrouter",
                prompt_tokens=150,
                completion_tokens=30,
                total_tokens=180,
            )

        runner.run = AsyncMock(side_effect=_fake_run)
        coordinator = NativeOrchestrationCoordinator(
            uow_factory=MagicMock(),
            github_adapter=MagicMock(),
            worktree_manager=MagicMock(spec=WorktreeManager),
            agent_runner=runner,
        )

        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            run = uow.orchestration_runs.get_by_id(run_id)
            run, val_ctx, val_err = await coordinator._prepare_opencode_stage_budget_context(
                uow, run, provider="opencode", role="thinking", stage="VALIDATE"
            )
            assert val_err is None and val_ctx is not None
            assessment = await coordinator._assess_complexity(
                tmp_path,
                "opencode",
                "Logo",
                "Body",
                project_id,
                "att-val-1",
                change_name="req-254-footer-svg",
                run_id=run_id,
                stage_budget=val_ctx.budget,
                stage_eligibility=val_ctx.eligibility,
                provider_base_url=val_ctx.provider_base_url,
                durable_budget_reserver=val_ctx.durable_reserver,
            )
            assert assessment.status == "VALID", (assessment.reason, assessment.structured_output)
            assert assessment.cost_evidence is not None
            val_settled = coordinator._settle_stage_cost(
                uow, run, "VALIDATE", {"cost_evidence": assessment.cost_evidence}, role="thinking"
            )
            assert val_settled["status"] == "SETTLED"
            uow.commit()

            run, ver_ctx, ver_err = await coordinator._prepare_opencode_stage_budget_context(
                uow, run, provider="opencode", role="execution", stage="VERIFY"
            )
            assert ver_err is None and ver_ctx is not None
            acquired = uow.claims.acquire_or_reacquire(
                claim_key=f"stage-invocation:{run_id}:VERIFY:cand-1",
                owner_instance_id="test-instance",
                lease_seconds=60,
            )
            claim = RecoveryClaimContext(
                claim_key=acquired.claim_key,
                owner_instance_id=acquired.owner_instance_id,
                fence_token=acquired.fence_token,
                lease_expires_at=acquired.lease_expires_at,
            )
            uow.commit()
            invocation = StageInvocation(
                attempt_id="att-ver-1",
                claim=claim,
                claim_key=claim.claim_key,
                candidate={"fingerprint": "cand-1"},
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
                "req-254-footer-svg",
                project_id=project_id,
                candidate_sha="a" * 40,
                attempt_id=invocation.attempt_id,
                run_id=run_id,
                stage_budget=ver_ctx.budget,
                stage_eligibility=ver_ctx.eligibility,
                provider_base_url=ver_ctx.provider_base_url,
                durable_budget_reserver=ver_ctx.durable_reserver,
            )
            assert verify_outcome.status == "COMPLETE"
            assert verify_outcome.cost_evidence is not None
            await coordinator._finish_stage_invocation(
                uow,
                run,
                invocation,
                verify_outcome.status,
                {"summary": verify_outcome.summary, "cost_evidence": verify_outcome.cost_evidence},
            )

            budget_payload = get_budget_usage(uow, project_id)
            assert len(budget_payload["ledger"]) == 2
            roles = {row["role"]: Decimal(str(row["amount_usd"])) for row in budget_payload["ledger"]}
            assert roles == {"thinking": Decimal("0.001200"), "execution": Decimal("0.001500")}
            model_row = budget_payload["token_usage_by_model"]["openrouter/minimax/minimax-m4"]
            assert model_row["call_count"] == 2
            assert model_row["amount_usd"] == Decimal("0.002700")
            assert model_row["total_tokens"] == 300

            # When VALIDATE ledger settlement fails, checkpoint stays intact and pending reason is recorded durably.
            coordinator._persist_complexity_assessment(
                run,
                assessment,
                attempt_id="att-val-1",
                model_identity="openrouter/minimax/minimax-m4",
                artifact_hashes={},
                context_hashes={},
                candidate_sha="a" * 40,
            )
            uow.orchestration_runs.save(run)
            uow.commit()
            real_save = uow.budget_ledger.save
            uow.budget_ledger.save = MagicMock(side_effect=RuntimeError("ledger unavailable"))
            pending = coordinator._settle_validate_cost_safely(
                uow,
                run,
                "att-val-1",
                {**assessment.cost_evidence, "usage_identity": f"usage:validate-pending-{run_id}"},
            )
            uow.budget_ledger.save = real_save
            assert pending["status"] == "UNSETTLED"
            assert pending["reason"] == "ledger_commit_required"
            reloaded = uow.orchestration_runs.get_by_id(run_id)
            assert reloaded.stop_details["complexity_assessment"]["status"] == "VALID"
            assert reloaded.stop_details["complexity_cost_settlement"]["status"] == "UNSETTLED"
            pending_events = [
                e for e in uow.orchestration_stage_events.list_by_run(run_id)
                if e.event_type == "STAGE_COST_SETTLEMENT_PENDING"
            ]
            assert len(pending_events) == 1
            assert pending_events[0].evidence_references["stage"] == "VALIDATE"

            # UPDATE (_run_native_boolean_stage + _run_propose_correction) and PR_PREPARE also settle cost.
            from minime.services.pr_preparer_service import PrPreparationInput

            async def _fake_update_and_pr(**kwargs):
                if kwargs.get("output_last_message_path") and "pr-preparer" in str(kwargs["output_last_message_path"]):
                    out = kwargs["output_last_message_path"]
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text('{"title":"feat: footer logo","body":"Refs #254"}', encoding="utf-8")
                    return AgentExecutionResult(
                        exit_code=0,
                        timed_out=False,
                        stdout=[],
                        stderr=[],
                        duration_ms=5,
                        final_response='{"title":"feat: footer logo","body":"Refs #254"}',
                        final_response_status="COMPLETE",
                        final_response_source="structured_file",
                        provider_used="openrouter",
                        model_used="openrouter/minimax/minimax-m4",
                        observed_cost_usd=Decimal("0.0009"),
                        usage_identity=f"usage:pr-prepare-{run_id}",
                        observed_at=datetime.now(UTC),
                        cost_source="opencode-response",
                        cost_model="openrouter/minimax/minimax-m4",
                        cost_provider="openrouter",
                        prompt_tokens=90,
                        completion_tokens=15,
                        total_tokens=105,
                    )
                return AgentExecutionResult(
                    exit_code=0,
                    timed_out=False,
                    stdout=[],
                    stderr=[],
                    duration_ms=5,
                    final_response="UPDATED",
                    final_response_status="COMPLETE",
                    final_response_source="stdout",
                    provider_used="openrouter",
                    model_used="openrouter/minimax/minimax-m4",
                    observed_cost_usd=Decimal("0.0008"),
                    usage_identity=f"usage:update-{run_id}",
                    observed_at=datetime.now(UTC),
                    cost_source="opencode-response",
                    cost_model="openrouter/minimax/minimax-m4",
                    cost_provider="openrouter",
                    prompt_tokens=80,
                    completion_tokens=10,
                    total_tokens=90,
                )

            runner.run = AsyncMock(side_effect=_fake_update_and_pr)
            update_ok = await coordinator._run_native_boolean_stage(
                uow,
                run,
                tmp_path,
                "UPDATE",
                lambda obs: coordinator._run_propose_correction(
                    tmp_path,
                    "opencode",
                    "req-254-footer-svg",
                    "err",
                    project_id=project_id,
                    process_start_observer=obs,
                    run_id=run_id,
                ),
            )
            assert update_ok is True
            title, body = await coordinator._prepare_semantic_pr_content(
                worktree_path=tmp_path,
                provider="opencode",
                project_id=project_id,
                run_id=run_id,
                pr_input=PrPreparationInput(
                    pr_type="PR1",
                    project_id=project_id,
                    repository="Pilopia/multiplo",
                    issue_number=254,
                    issue_title="Logo",
                    change_name="req-254-footer-svg",
                    base_branch="main",
                    candidate_branch="feat/254",
                    candidate_sha="a" * 40,
                    change_summary="summary",
                    test_evidence="passed",
                    complexity="low",
                ),
                request_body="body",
                uow=uow,
                run=run,
            )
            assert title == "feat: footer logo"
            assert body == "Refs #254"
            after_all = get_budget_usage(uow, project_id)
            assert len(after_all["ledger"]) == 4
            assert after_all["token_usage_by_model"]["openrouter/minimax/minimax-m4"]["amount_usd"] == Decimal("0.004400")

            # UPDATE with workflow_handoff=HUMAN_REQUIRED preserves human gate, returns False, and settles cost.
            from types import SimpleNamespace

            async def _fake_update_handoff(**kwargs):
                return AgentExecutionResult(
                    exit_code=0,
                    timed_out=False,
                    stdout=[],
                    stderr=[],
                    duration_ms=5,
                    final_response="QUESTION",
                    final_response_status="COMPLETE",
                    final_response_source="stdout",
                    workflow_handoff_required=True,
                    workflow_handoff=SimpleNamespace(
                        status="HUMAN_REQUIRED",
                        summary="Clarify target logo asset",
                        pending=["Use SVG?", "Keep PNG?"],
                    ),
                    provider_used="openrouter",
                    model_used="openrouter/minimax/minimax-m4",
                    observed_cost_usd=Decimal("0.0006"),
                    usage_identity=f"usage:update-human-{run_id}",
                    observed_at=datetime.now(UTC),
                    cost_source="opencode-response",
                    cost_model="openrouter/minimax/minimax-m4",
                    cost_provider="openrouter",
                    prompt_tokens=60,
                    completion_tokens=10,
                    total_tokens=70,
                )

            runner.run = AsyncMock(side_effect=_fake_update_handoff)
            handoff_res = await coordinator._route_proposal_changes_required(
                uow=uow,
                project_id=project_id,
                run=run,
                result={
                    "findings": [
                        {
                            "severity": "MAJOR",
                            "location": "proposal.md",
                            "violated_requirement": "logo clarity",
                            "expected_correction": "clarify svg",
                        }
                    ],
                    "artifact_hashes": {"proposal.md": "old"},
                },
                worktree_path=tmp_path,
                thinker_provider="opencode",
                change_name="req-254-footer-svg",
            )
            assert handoff_res.status == "HUMAN_REQUIRED"
            assert handoff_res.human_payload["gate"] == "native_update_human_required"
            assert handoff_res.human_payload["question"] == "Clarify target logo asset"
            reloaded_after_handoff = uow.orchestration_runs.get_by_id(run_id)
            assert reloaded_after_handoff.stop_details["human_payload"]["question"] == "Clarify target logo asset"
            human_events = [
                e for e in uow.orchestration_stage_events.list_by_run(run_id)
                if e.event_type == "STAGE_INVOCATION_HUMAN_REQUIRED"
            ]
            assert len(human_events) == 1
            assert runner.run.call_count == 1

            # Re-entering without operator response preserves gate and does NOT re-invoke the model.
            no_reply_res = await coordinator._route_proposal_changes_required(
                uow=uow,
                project_id=project_id,
                run=reloaded_after_handoff,
                result={
                    "findings": [
                        {
                            "severity": "MAJOR",
                            "location": "proposal.md",
                            "violated_requirement": "logo clarity",
                            "expected_correction": "clarify svg",
                        }
                    ],
                    "artifact_hashes": {"proposal.md": "old"},
                },
                worktree_path=tmp_path,
                thinker_provider="opencode",
                change_name="req-254-footer-svg",
            )
            assert no_reply_res.status == "HUMAN_REQUIRED"
            assert no_reply_res.human_payload["gate"] == "native_update_human_required"
            assert runner.run.call_count == 1

            # With linked operator response, continuation runs once and receives the operator decision.
            seen_prompts: list[str] = []

            async def _fake_update_after_reply(**kwargs):
                seen_prompts.append(kwargs["prompt_context"])
                return AgentExecutionResult(
                    exit_code=0,
                    timed_out=False,
                    stdout=[],
                    stderr=[],
                    duration_ms=5,
                    final_response="UPDATED",
                    final_response_status="COMPLETE",
                    final_response_source="stdout",
                    provider_used="openrouter",
                    model_used="openrouter/minimax/minimax-m4",
                    observed_cost_usd=Decimal("0.0004"),
                    usage_identity=f"usage:update-resumed-{run_id}",
                    observed_at=datetime.now(UTC),
                    cost_source="opencode-response",
                    cost_model="openrouter/minimax/minimax-m4",
                    cost_provider="openrouter",
                    prompt_tokens=40,
                    completion_tokens=10,
                    total_tokens=50,
                )

            runner.run = AsyncMock(side_effect=_fake_update_after_reply)
            resumed_res = await coordinator._route_proposal_changes_required(
                uow=uow,
                project_id=project_id,
                run=reloaded_after_handoff,
                result={
                    "findings": [
                        {
                            "severity": "MAJOR",
                            "location": "proposal.md",
                            "violated_requirement": "logo clarity",
                            "expected_correction": "clarify svg",
                        }
                    ],
                    "artifact_hashes": {"proposal.md": "old"},
                },
                worktree_path=tmp_path,
                thinker_provider="opencode",
                change_name="req-254-footer-svg",
                operator_clarification="Use SVG?",
            )
            assert runner.run.call_count == 1
            assert "Use SVG?" in seen_prompts[0]
            assert resumed_res.status == "RUNNING"

            # PR_PREPARE with invalid JSON still settles billed provider cost before raising ValueError.
            async def _fake_pr_invalid(**kwargs):
                return AgentExecutionResult(
                    exit_code=0,
                    timed_out=False,
                    stdout=[],
                    stderr=[],
                    duration_ms=5,
                    final_response="not-json",
                    final_response_status="COMPLETE",
                    final_response_source="structured_file",
                    provider_used="openrouter",
                    model_used="openrouter/minimax/minimax-m4",
                    observed_cost_usd=Decimal("0.0005"),
                    usage_identity=f"usage:pr-invalid-{run_id}",
                    observed_at=datetime.now(UTC),
                    cost_source="opencode-response",
                    cost_model="openrouter/minimax/minimax-m4",
                    cost_provider="openrouter",
                    prompt_tokens=50,
                    completion_tokens=10,
                    total_tokens=60,
                )

            runner.run = AsyncMock(side_effect=_fake_pr_invalid)
            with pytest.raises(ValueError, match="title/body"):
                await coordinator._prepare_semantic_pr_content(
                    worktree_path=tmp_path,
                    provider="opencode",
                    project_id=project_id,
                    run_id=run_id,
                    pr_input=PrPreparationInput(
                        pr_type="PR1",
                        project_id=project_id,
                        repository="Pilopia/multiplo",
                        issue_number=254,
                        issue_title="Logo",
                        change_name="req-254-footer-svg",
                        base_branch="main",
                        candidate_branch="feat/254",
                        candidate_sha="a" * 40,
                        change_summary="summary",
                        test_evidence="passed",
                        complexity="low",
                    ),
                    request_body="body",
                    uow=uow,
                    run=run,
                )
            after_invalid = get_budget_usage(uow, project_id)
            assert len(after_invalid["ledger"]) == 7
            assert after_invalid["token_usage_by_model"]["openrouter/minimax/minimax-m4"]["amount_usd"] == Decimal("0.005900")
    finally:
        with engine.begin() as conn:
            conn.execute(text("delete from budget_ledger where project_id = :id"), {"id": project_id})
            conn.execute(text("delete from budget_reservations where project_id = :id"), {"id": project_id})
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()


@pytest.mark.skipif(not DATABASE_URL, reason="MINIME_TEST_DATABASE_URL is not configured")
@pytest.mark.asyncio
async def test_postgres_execute_project_request_once_apply_to_verify_and_pr(
    tmp_path: Path, monkeypatch
) -> None:
    """Real Postgres 17: _execute_project_request_once traverses APPLY -> VERIFY -> PR1 with budget & settlement."""
    from minime.adapters.provider_adapter import get_provider_adapter
    from minime.api.app import get_budget_usage

    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    worktree = tmp_path / "wt"
    subprocess.run(["git", "clone", "-q", str(bare), str(worktree)], check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=worktree, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=worktree, check=True)
    (worktree / ".git" / "info" / "exclude").write_text(".minime/\n", encoding="utf-8")
    change_dir = worktree / "openspec" / "changes" / "req-254-footer-svg"
    change_dir.mkdir(parents=True, exist_ok=True)
    (change_dir / "proposal.md").write_text("# Logo\n", encoding="utf-8")
    (change_dir / "tasks.md").write_text("- [x] 1.1 Update footer logo\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=worktree, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=worktree, check=True)
    subprocess.run(["git", "push", "-q", "-u", "origin", "HEAD:main"], cwd=worktree, check=True)
    subprocess.run(["git", "checkout", "-q", "-b", "feat/254"], cwd=worktree, check=True)
    base_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=worktree, text=True).strip()

    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id = f"multiplo-{uuid4().hex[:8]}"
    snapshot_id, run_id, job_id = (str(uuid4()) for _ in range(3))
    api_key = "test-openrouter-key"
    account_fingerprint = hashlib.sha256(api_key.encode()).hexdigest()
    monkeypatch.setenv("TEST_OPENROUTER_API_KEY", api_key)
    app_config = AppConfig(
        providers={
            "openrouter": ProviderConfig(
                base_url="https://openrouter.ai/api/v1",
                api_key_env="TEST_OPENROUTER_API_KEY",
            )
        }
    )
    monkeypatch.setattr("minime.config.load_config", lambda: app_config)
    monkeypatch.setattr("minime.services.agent_runner.load_config", lambda: app_config)

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(
                    project_id=project_id,
                    display_name="Multiplo Normal Dispatch",
                    repository="Pilopia/multiplo",
                    agent_profiles={
                        "thinking": {
                            "agent_id": "opencode",
                            "model_id": "openrouter/minimax/minimax-m4",
                            "provider_id": "openrouter",
                            "harness_id": "opencode",
                            "route": "openrouter",
                        },
                        "execution": {
                            "agent_id": "opencode",
                            "model_id": "openrouter/minimax/minimax-m4",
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
                    change_name="req-254-footer-svg",
                    implementer_role="execution",
                )
            )
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity="openrouter/minimax/minimax-m4",
                    routed_model_identity="openrouter/minimax/minimax-m4",
                    prompt_price_per_token=Decimal("0.0000008"),
                    output_price_per_token=Decimal("0.0000031"),
                    source="operator_verified",
                    provider="openrouter",
                    account_fingerprint=account_fingerprint,
                    billing_origin="openrouter",
                )
            )
            now = datetime.now(UTC)
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="req-254-footer-svg",
                    payload={
                        "provider": "openrouter",
                        "model": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account_fingerprint,
                        "source_invocation_id": "cap-e2e-flow-1",
                        "quota_scope": "openrouter_api_key_effective_budget",
                        "observed_at": now.isoformat(),
                        "expires_at": (now + timedelta(seconds=60)).isoformat(),
                        "source": get_provider_adapter("openrouter", app_config).capacity_source_signal.value,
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
                    change_name="req-254-footer-svg",
                    base_sha=base_sha,
                    active_job_id=job_id,
                    branch_name="feat/254",
                    worktree_path=str(worktree),
                    current_stage=OrchestrationStage.READY_TO_APPLY,
                    stop_details={
                        "complexity": "low",
                        "issue_number": 254,
                        "issue_title": "Logo",
                        "request_normalization": {"normalized_body": "Update footer logo"},
                    },
                )
            )
            uow.commit()

        runner = MagicMock(spec=CliAgentRunner)
        runner.resolve_workflow.side_effect = lambda **kw: MagicMock(
            dispatch_command=f"/openspec-{kw.get('operation', 'apply')}"
        )
        stages_seen: list[str] = []
        controlled_launches: list[str] = []

        async def _fake_stage_run(**kwargs):
            assert kwargs["stage_budget"] is not None
            assert kwargs["stage_eligibility"] is not None
            assert kwargs["durable_budget_reserver"] is not None
            assert kwargs.get("allow_insecure_local_provider", False) is False
            op = kwargs["workflow"].dispatch_command
            stages_seen.append(op)
            if op == "/openspec-apply":
                kwargs["execution_identity_observer"](
                    {
                        "provider_id": "openrouter",
                        "model_id": "openrouter/minimax/minimax-m4",
                        "account_fingerprint": account_fingerprint,
                    }
                )
                controlled_launches.append("apply")
                (worktree / "logo.svg").write_text("<svg/>\n", encoding="utf-8")
                subprocess.run(["git", "add", "logo.svg"], cwd=worktree, check=True)
                subprocess.run(["git", "commit", "-q", "-m", "feat: logo"], cwd=worktree, check=True)
                return AgentExecutionResult(
                    exit_code=0,
                    timed_out=False,
                    stdout=[],
                    stderr=[],
                    duration_ms=5,
                    final_response="APPLY_COMPLETE",
                    final_response_status="COMPLETE",
                    final_response_source="stdout",
                    provider_used="openrouter",
                    model_used="openrouter/minimax/minimax-m4",
                    observed_cost_usd=Decimal("0.0020"),
                    usage_identity=f"usage:flow-apply-{run_id}",
                    observed_at=datetime.now(UTC),
                    cost_source="opencode-response",
                    cost_model="openrouter/minimax/minimax-m4",
                    cost_provider="openrouter",
                    prompt_tokens=200,
                    completion_tokens=40,
                    total_tokens=240,
                )
            if op == "/openspec-verify":
                effective = hashlib.sha256(
                    os.environ["TEST_OPENROUTER_API_KEY"].encode()
                ).hexdigest()
                assert kwargs.get("approved_account_fingerprint") == effective
                controlled_launches.append("verify")
                out = kwargs["output_last_message_path"]
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text('{"verdict":"READY_TO_MERGE","summary":"ok","findings":[]}', encoding="utf-8")
                return AgentExecutionResult(
                    exit_code=0,
                    timed_out=False,
                    stdout=[],
                    stderr=[],
                    duration_ms=5,
                    final_response='{"verdict":"READY_TO_MERGE","summary":"ok","findings":[]}',
                    final_response_status="COMPLETE",
                    final_response_source="structured_file",
                    provider_used="openrouter",
                    model_used="openrouter/minimax/minimax-m4",
                    observed_cost_usd=Decimal("0.0015"),
                    usage_identity=f"usage:flow-verify-{run_id}",
                    observed_at=datetime.now(UTC),
                    cost_source="opencode-response",
                    cost_model="openrouter/minimax/minimax-m4",
                    cost_provider="openrouter",
                    prompt_tokens=150,
                    completion_tokens=30,
                    total_tokens=180,
                )
            out = kwargs["output_last_message_path"]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text('{"title":"feat: footer logo","body":"Refs #254"}', encoding="utf-8")
            return AgentExecutionResult(
                exit_code=0,
                timed_out=False,
                stdout=[],
                stderr=[],
                duration_ms=5,
                final_response='{"title":"feat: footer logo","body":"Refs #254"}',
                final_response_status="COMPLETE",
                final_response_source="structured_file",
                provider_used="openrouter",
                model_used="openrouter/minimax/minimax-m4",
                observed_cost_usd=Decimal("0.0005"),
                usage_identity=f"usage:flow-pr-{run_id}",
                observed_at=datetime.now(UTC),
                cost_source="opencode-response",
                cost_model="openrouter/minimax/minimax-m4",
                cost_provider="openrouter",
                prompt_tokens=50,
                completion_tokens=10,
                total_tokens=60,
            )

        runner.run = AsyncMock(side_effect=_fake_stage_run)
        github = MagicMock()
        github.get_issue = AsyncMock(
            return_value=ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github",
                data={"number": 254, "title": "Logo", "body": "Update footer logo", "state": "open"},
            )
        )
        github.get_default_branch = AsyncMock(return_value="main")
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
        github.push_branch = MagicMock(
            side_effect=lambda **kw: ExternalActionResult(
                outcome=ExternalOutcome.SUCCESS,
                source_adapter="github",
                data=kw["candidate_sha"],
            )
        )
        wt_mgr = MagicMock(spec=WorktreeManager)
        wt_info = WorktreeInfo(
            path=worktree,
            branch_name="feat/254",
            base_sha=base_sha,
        )
        wt_mgr.ensure_worktree = AsyncMock(return_value=wt_info)
        wt_mgr.create_request_worktree = AsyncMock(return_value=wt_info)
        final_res = None
        # Reopen PostgreSQL between every scheduler boundary to prove Verify
        # reads Apply identity from durable state, not from this test process.
        for _ in range(10):
            with Session() as coord_session:
                coord_uow = PostgresPersistenceUnitOfWork(coord_session)
                coordinator = NativeOrchestrationCoordinator(
                    uow_factory=lambda: coord_uow,
                    github_adapter=github,
                    worktree_manager=wt_mgr,
                    agent_runner=runner,
                    semantic_pr_agent=True,
                )
                coordinator._run_automated_tests = AsyncMock(return_value=(True, "1 passed"))
                final_res = await coordinator.execute_project_request(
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
        assert github.create_pull_request.await_count == 1, (
            f"final_res={final_res!r}, stages_seen={stages_seen!r}"
        )
        assert stages_seen == ["/openspec-apply", "/openspec-verify", "/openspec-pr_prepare"]
        assert controlled_launches == ["apply", "verify"]

        with Session() as read_session:
            read_uow = PostgresPersistenceUnitOfWork(read_session)
            payload = get_budget_usage(read_uow, project_id)
            assert len(payload["ledger"]) == 3
            row = payload["token_usage_by_model"]["openrouter/minimax/minimax-m4"]
            assert row["call_count"] == 3
            assert row["amount_usd"] == Decimal("0.004000")
            assert row["total_tokens"] == 480
    finally:
        with engine.begin() as conn:
            conn.execute(text("delete from budget_ledger where project_id = :id"), {"id": project_id})
            conn.execute(text("delete from budget_reservations where project_id = :id"), {"id": project_id})
            conn.execute(
                text("delete from project_managed_repository_bindings where project_id = :id"),
                {"id": project_id},
            )
        _cleanup_postgres_rows(engine, project_id=project_id, run_id=run_id, snapshot_id=snapshot_id)
        engine.dispose()
