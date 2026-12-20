"""Durable cumulative stage-budget reservation through PostgreSQL row locks."""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from minime.config import AppConfig, OpenCodeCapabilityConfig, ProjectConfig
from minime.db.repository import PostgresBudgetReservationRepository, PostgresPersistenceUnitOfWork
from minime.domain.enums import EventType
from minime.domain.models import (
    BudgetReservation,
    Event,
    Job,
    OpenRouterPricingSnapshot,
    OrchestrationRun,
    Project,
)
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator


def test_coordinator_opens_one_durable_stage_budget_and_reuses_it(
    tmp_path, monkeypatch
):
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id, job_id, snapshot_id, run_id = (str(uuid4()) for _ in range(4))
    api_key = "simulated-account-key"
    account = hashlib.sha256(api_key.encode()).hexdigest()
    try:
        Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(project_id=project_id, display_name="Coordinator budget E2E", repository="test/budget")
            )
            uow.flush()
            uow.jobs.save(
                Job(job_id=job_id, project_id=project_id, change_name="issue-718", implementer_role="opencode")
            )
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity="vendor/test-model",
                    routed_model_identity="vendor/test-model",
                    prompt_price_per_token=Decimal("0.000001"),
                    output_price_per_token=Decimal("0.000002"),
                    source="operator_verified",
                    provider="openrouter",
                    account_fingerprint=account,
                    billing_origin="openrouter",
                )
            )
            capacity_time = datetime.now(UTC)
            uow.events.save(
                Event(
                    event_type=EventType.PROVIDER_CAPACITY_OBSERVED,
                    project_id=project_id,
                    change_id="issue-718",
                    payload={
                        "provider": "openrouter",
                        "model": "vendor/test-model",
                        "account_fingerprint": account,
                        "state": "AVAILABLE",
                        "ordinary_usage_allowed": True,
                        "source": "provider_read_only_capacity",
                        "source_invocation_id": "isolated-test-capacity-probe",
                        "quota_scope": "simulated-account:vendor/test-model",
                        "available_budget_usd": "1.00",
                        "observed_at": capacity_time.isoformat(),
                        "expires_at": (capacity_time + timedelta(seconds=45)).isoformat(),
                    },
                    timestamp=capacity_time,
                )
            )
            uow.commit()

        monkeypatch.setattr(
            "minime.config.load_config",
            lambda: AppConfig(
                openrouter={"base_url": "http://127.0.0.1:37971/v1"},
                projects={
                    project_id: ProjectConfig(
                        repository="test/budget",
                        opencode=OpenCodeCapabilityConfig(
                            enabled=True,
                            provider="openrouter",
                            model="vendor/test-model",
                            api_key_env="TEST_OPENROUTER_API_KEY",
                            roles=["execution"],
                        ),
                    )
                },
            ),
        )
        monkeypatch.setenv("TEST_OPENROUTER_API_KEY", api_key)
        run = OrchestrationRun(
            run_id=run_id,
            project_id=project_id,
            change_name="issue-718",
            base_sha="test-base-sha",
            active_job_id=job_id,
        )

        reservation_id = None
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            context, reason = NativeOrchestrationCoordinator._resolve_opencode_apply_budget(uow, run)
            assert reason is None
            assert context is not None
            reservation_id = context.budget.reservation_id
            assert context.budget.max_cost_usd is None
            assert context.budget.max_requests is None
            assert context.budget.max_input_tokens is None
            assert context.budget.max_output_tokens is None
            first = context.durable_reserver(
                input_tokens=100_000,
                output_tokens=50_000,
                amount_usd=Decimal("0.11"),
            )
            assert first is not None and first[0] is True and first[2] == 1

        # Simulate a Mini me process restart: reconstruct the UOW and resolve the
        # same Run/stage authorization; the PostgreSQL reservation id is reused.
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            restarted, reason = NativeOrchestrationCoordinator._resolve_opencode_apply_budget(
                uow, run
            )
            assert reason is None and restarted is not None
            assert restarted.budget.reservation_id == reservation_id
            allowed = restarted.durable_reserver(
                input_tokens=100_000,
                output_tokens=50_000,
                amount_usd=Decimal("0.80"),
            )
            assert allowed is not None and allowed[0] is True and allowed[2] == 2
            allowed_over_informational = restarted.durable_reserver(
                input_tokens=100_000,
                output_tokens=50_000,
                amount_usd=Decimal("0.10"),
            )
            assert (
                allowed_over_informational is not None
                and allowed_over_informational[0] is True
                and allowed_over_informational[2] == 3
            )

        with Session() as session:
            persisted = PostgresBudgetReservationRepository(session).get_by_id(reservation_id)
            assert persisted is not None
            assert persisted.max_requests is None
            assert persisted.max_input_tokens is None
            assert persisted.max_output_tokens is None
            assert persisted.consumed_requests == 3
            assert persisted.consumed_amount_usd == Decimal("1.01")
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("delete from budget_reservations where project_id = :id"),
                {"id": project_id},
            )
            connection.execute(
                text("delete from orchestration_stage_events where run_id = :id"),
                {"id": run_id},
            )
            connection.execute(text("delete from events where project_id = :id"), {"id": project_id})
            connection.execute(text("delete from openrouter_pricing_snapshots where id = :id"), {"id": snapshot_id})
            connection.execute(text("delete from jobs where id = :id"), {"id": job_id})
            connection.execute(text("delete from projects where id = :id"), {"id": project_id})
        engine.dispose()

DATABASE_URL = os.environ.get("MINIME_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="MINIME_TEST_DATABASE_URL must target an isolated PostgreSQL test database",
)


def test_stage_budget_counters_survive_repository_recreation_and_block_before_send():
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    project_id, job_id, reservation_id, snapshot_id = (str(uuid4()) for _ in range(4))
    account = "a" * 64
    run_id = str(uuid4())
    authorization_id = str(uuid4())
    try:
        with engine.connect() as connection:
            assert connection.execute(text("select current_database()")).scalar_one() == "minime_test"

        Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        with Session() as session:
            uow = PostgresPersistenceUnitOfWork(session)
            uow.projects.save(
                Project(project_id=project_id, display_name="Stage budget E2E", repository="test/budget")
            )
            uow.flush()
            uow.jobs.save(
                Job(job_id=job_id, project_id=project_id, change_name="budget-e2e", implementer_role="opencode")
            )
            uow.pricing_snapshots.save(
                OpenRouterPricingSnapshot(
                    snapshot_id=snapshot_id,
                    canonical_model_identity="vendor/test-model",
                    routed_model_identity="test-model",
                    prompt_price_per_token=Decimal("0.000001"),
                    output_price_per_token=Decimal("0.000002"),
                    source="operator_verified",
                    provider="openrouter",
                    account_fingerprint=account,
                    billing_origin="openrouter",
                )
            )
            uow.flush()
            uow.budget_reservations.save(
                BudgetReservation(
                    reservation_id=reservation_id,
                    project_id=project_id,
                    job_id=job_id,
                    run_id=run_id,
                    change_id="issue-718",
                    role="execution",
                    canonical_model_identity="vendor/test-model",
                    reserved_amount_usd=Decimal("0.001000"),
                    status="RESERVED",
                    pricing_snapshot_id=snapshot_id,
                    provider="openrouter",
                    account_fingerprint=account,
                    stage="APPLY",
                    billing_origin="openrouter",
                    authorization_id=authorization_id,
                    idempotency_key=f"stage-budget:{reservation_id}",
                    max_requests=4,
                    max_input_tokens=500,
                    max_output_tokens=100,
                )
            )
            uow.commit()

        # Recreate the repository after every request, matching gateway/process restarts.
        for expected_request in (1, 2):
            with Session() as session:
                result = PostgresBudgetReservationRepository(session).reserve_stage_request(
                    reservation_id=reservation_id,
                    project_id=project_id,
                    run_id=run_id,
                    model="vendor/test-model",
                    provider="openrouter",
                    account_fingerprint=account,
                    authorization_id=authorization_id,
                    input_tokens=100,
                    output_tokens=20,
                    amount_usd=Decimal("0.0003"),
                )
                assert result is not None
                assert result[0] is True
                assert result[2] == expected_request
                session.commit()

        with Session() as session:
            blocked = PostgresBudgetReservationRepository(session).reserve_stage_request(
                reservation_id=reservation_id,
                project_id=project_id,
                run_id=run_id,
                model="vendor/test-model",
                provider="openrouter",
                account_fingerprint=account,
                authorization_id=authorization_id,
                input_tokens=100,
                output_tokens=20,
                amount_usd=Decimal("0.0005"),
            )
            assert blocked is not None
            assert blocked[:2] == (False, "USD_LIMIT_EXCEEDED")
            session.commit()

        with Session() as session:
            persisted = PostgresBudgetReservationRepository(session).get_by_id(reservation_id)
            assert persisted is not None
            assert persisted.consumed_requests == 2
            assert persisted.consumed_input_tokens == 200
            assert persisted.consumed_output_tokens == 40
            assert persisted.consumed_amount_usd == Decimal("0.000600")
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("delete from budget_reservations where id = :id"), {"id": reservation_id}
            )
            connection.execute(
                text("delete from openrouter_pricing_snapshots where id = :id"), {"id": snapshot_id}
            )
            connection.execute(text("delete from jobs where id = :id"), {"id": job_id})
            connection.execute(text("delete from projects where id = :id"), {"id": project_id})
        engine.dispose()
