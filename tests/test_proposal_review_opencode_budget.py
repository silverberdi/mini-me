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


def test_close_failed_stage_job_marks_running_job_failed_and_clears_active_job_id() -> None:
    from minime.domain.enums import JobStatus

    job = SimpleNamespace(job_id="job-orphan-1", status=JobStatus.RUNNING)
    saved_jobs: list = []
    updated_active_jobs: list = []
    fresh_run = SimpleNamespace(run_id="run-1", active_job_id="job-orphan-1")
    stale_run = SimpleNamespace(run_id="run-1", active_job_id=None)

    uow = SimpleNamespace(
        orchestration_runs=SimpleNamespace(
            get_by_id=lambda rid: fresh_run if rid == "run-1" else None,
            update_active_job=lambda rid, jid: updated_active_jobs.append((rid, jid)),
        ),
        jobs=SimpleNamespace(
            get_by_id=lambda jid: job if jid == "job-orphan-1" else None,
            save=lambda j: saved_jobs.append(j),
        ),
    )

    NativeOrchestrationCoordinator._close_failed_stage_job(uow, stale_run)

    assert job.status == JobStatus.FAILED
    assert saved_jobs == [job]
    assert updated_active_jobs == [("run-1", None)]


def test_opencode_budget_accepts_deepseek_direct_billing_origin() -> None:
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal
    import hashlib
    from minime.services.opencode_budget import prepare_authorized_opencode_stage_budget

    now = datetime.now(UTC)
    acct_fp = hashlib.sha256(b"sk-test").hexdigest()
    cap = SimpleNamespace(
        enabled=True,
        provider="deepseek",
        model="deepseek/deepseek-v4-pro",
        api_key_env="DEEPSEEK_API_KEY",
        stage_max_cost_usd=None,
        stage_max_requests=None,
        stage_max_input_tokens=None,
        stage_max_output_tokens=None,
    )
    event = SimpleNamespace(
        event_type=SimpleNamespace(value="PROVIDER_CAPACITY_OBSERVED"),
        payload={
            "provider": "deepseek",
            "model": "deepseek/deepseek-v4-pro",
            "account_fingerprint": acct_fp,
            "source": "deepseek_account_balance",
            "source_invocation_id": "inv-1",
            "observed_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=60)).isoformat(),
            "ordinary_usage_allowed": True,
            "quota_scope": "deepseek_direct_account_balance",
            "available_budget_usd": "35.85",
            "state": "AVAILABLE",
        },
    )
    snapshot = SimpleNamespace(
        snapshot_id="snap-1",
        is_verified=True,
        provider="deepseek",
        account_fingerprint=acct_fp,
        billing_origin="deepseek_direct",
        canonical_model_identity="deepseek/deepseek-v4-pro",
        currency="USD",
        observed_at=now,
        prompt_price_per_token=Decimal("0.00000132"),
        output_price_per_token=Decimal("0.00000396"),
        additional_cost_per_request=Decimal("0"),
    )
    reservation_store: dict = {}
    uow = SimpleNamespace(
        events=SimpleNamespace(list_events=lambda **_: [event]),
        pricing_snapshots=SimpleNamespace(list_by_model=lambda *_: [snapshot]),
        budget_reservations=SimpleNamespace(
            get_by_idempotency_key=lambda k: reservation_store.get(k),
            save=lambda r: reservation_store.setdefault(r.idempotency_key, r),
        ),
        session=None,
    )
    run = SimpleNamespace(
        run_id="run-1",
        project_id="mini-me",
        change_name="req-837",
        active_job_id="job-1",
    )

    ctx, err = prepare_authorized_opencode_stage_budget(
        uow=uow,
        run=run,
        capability=cap,
        role="independent_review",
        billing_account_key="sk-test",
        provider_base_url="https://api.deepseek.com/v1",
        stage="PROPOSAL_REVIEW",
    )
    # Reaches database bind check after passing billing_origin="deepseek_direct" pricing snapshot match
    assert ctx is None
    assert err == "OPENCODE_DURABLE_BUDGET_DATABASE_UNAVAILABLE"


def test_opencode_budget_strips_deepseek_prefix_from_wire_model() -> None:
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal
    import hashlib
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from minime.services.opencode_budget import prepare_authorized_opencode_stage_budget

    now = datetime.now(UTC)
    acct_fp = hashlib.sha256(b"sk-test").hexdigest()
    cap = SimpleNamespace(
        enabled=True,
        provider="deepseek",
        model="deepseek/deepseek-v4-pro",
        api_key_env="DEEPSEEK_API_KEY",
        stage_max_cost_usd=None,
        stage_max_requests=None,
        stage_max_input_tokens=None,
        stage_max_output_tokens=None,
    )
    event = SimpleNamespace(
        event_type=SimpleNamespace(value="PROVIDER_CAPACITY_OBSERVED"),
        payload={
            "provider": "deepseek",
            "model": "deepseek/deepseek-v4-pro",
            "account_fingerprint": acct_fp,
            "source": "deepseek_account_balance",
            "source_invocation_id": "inv-1",
            "observed_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=60)).isoformat(),
            "ordinary_usage_allowed": True,
            "quota_scope": "deepseek_direct_account_balance",
            "available_budget_usd": "35.85",
            "state": "AVAILABLE",
        },
    )
    snapshot = SimpleNamespace(
        snapshot_id="snap-1",
        is_verified=True,
        provider="deepseek",
        account_fingerprint=acct_fp,
        billing_origin="deepseek_direct",
        canonical_model_identity="deepseek/deepseek-v4-pro",
        routed_model_identity="deepseek/deepseek-v4-pro",
        currency="USD",
        observed_at=now,
        prompt_price_per_token=Decimal("0.00000132"),
        output_price_per_token=Decimal("0.00000396"),
        additional_cost_per_request=Decimal("0"),
    )
    reservation_store: dict = {}
    engine = create_engine("sqlite:///:memory:")
    Session = sessionmaker(bind=engine)
    with Session() as session:
        uow = SimpleNamespace(
            events=SimpleNamespace(list_events=lambda **_: [event]),
            pricing_snapshots=SimpleNamespace(list_by_model=lambda *_: [snapshot]),
            budget_reservations=SimpleNamespace(
                get_by_idempotency_key=lambda k: reservation_store.get(k),
                save=lambda r: reservation_store.setdefault(r.idempotency_key, r),
            ),
            session=session,
            commit=lambda: None,
        )
        run = SimpleNamespace(
            run_id="run-1",
            project_id="mini-me",
            change_name="req-837",
            active_job_id="job-1",
        )
        ctx, err = prepare_authorized_opencode_stage_budget(
            uow=uow,
            run=run,
            capability=cap,
            role="independent_review",
            billing_account_key="sk-test",
            provider_base_url="https://api.deepseek.com/v1",
            stage="PROPOSAL_REVIEW",
        )
    assert err is None
    assert ctx is not None
    assert ctx.budget.canonical_model == "deepseek/deepseek-v4-pro"
    assert ctx.budget.wire_model == "deepseek-v4-pro"


@pytest.mark.asyncio
async def test_run_code_review_injects_opencode_stage_budget(tmp_path) -> None:
    coord, captured = _make_coordinator()
    coverage_manifest = NativeOrchestrationCoordinator._context_manifest({"paths": "x"})
    payload_manifest = NativeOrchestrationCoordinator._context_manifest({"diff": "ok"})
    coord._code_review_input = AsyncMock(
        return_value=(
            "diff --git a/x b/x\n+ok\n",
            {
                "changed_files": 1,
                "source_coverage_complete": True,
                "included_paths": ["x"],
                "coverage_manifest": coverage_manifest,
                "payload_manifest": payload_manifest,
                "context_manifest": payload_manifest,
            },
        )
    )
    coord._configured_review_context_tokens = MagicMock(return_value=None)
    sentinel_budget = object()
    sentinel_eligibility = object()
    sentinel_reserver = object()
    budget_ctx = SimpleNamespace(
        budget=sentinel_budget,
        eligibility=sentinel_eligibility,
        provider_base_url="https://api.deepseek.com",
        durable_reserver=sentinel_reserver,
    )
    run = SimpleNamespace(run_id="run-837-code-test", project_id="mini-me")
    uow = MagicMock()
    coord._prepare_opencode_stage_budget_context = AsyncMock(return_value=(run, budget_ctx, None))

    result = await coord._run_code_review(
        tmp_path,
        "opencode",
        "req-837",
        project_id="mini-me",
        candidate_sha="abc123",
        uow=uow,
        run=run,
    )

    assert result["status"] == "approved"
    coord._prepare_opencode_stage_budget_context.assert_awaited_once_with(
        uow,
        run,
        provider="opencode",
        role="independent_review",
        stage="CODE_REVIEW",
    )
    assert captured["run_id"] == "run-837-code-test"
    assert captured["stage_budget"] is sentinel_budget
    assert captured["stage_eligibility"] is sentinel_eligibility
    assert captured["provider_base_url"] == "https://api.deepseek.com"
    assert captured["durable_budget_reserver"] is sentinel_reserver


@pytest.mark.asyncio
async def test_run_code_review_fails_closed_on_budget_error(tmp_path) -> None:
    coord, captured = _make_coordinator()
    coverage_manifest = NativeOrchestrationCoordinator._context_manifest({"paths": "x"})
    payload_manifest = NativeOrchestrationCoordinator._context_manifest({"diff": "ok"})
    coord._code_review_input = AsyncMock(
        return_value=(
            "diff --git a/x b/x\n+ok\n",
            {
                "changed_files": 1,
                "source_coverage_complete": True,
                "included_paths": ["x"],
                "coverage_manifest": coverage_manifest,
                "payload_manifest": payload_manifest,
                "context_manifest": payload_manifest,
            },
        )
    )
    coord._configured_review_context_tokens = MagicMock(return_value=None)
    run = SimpleNamespace(run_id="run-837-code-err", project_id="mini-me")
    uow = MagicMock()
    coord._prepare_opencode_stage_budget_context = AsyncMock(
        return_value=(run, None, "PRIMARY_STAGE_BUDGET_GATE_UNAVAILABLE")
    )

    result = await coord._run_code_review(
        tmp_path,
        "opencode",
        "req-837",
        project_id="mini-me",
        candidate_sha="abc123",
        uow=uow,
        run=run,
    )

    assert result["status"] == "provider_error"
    assert result["error"] == "PRIMARY_STAGE_BUDGET_GATE_UNAVAILABLE"
    assert captured == {}


def test_review_attempt_never_started_process_distinguishes_spawned_vs_unspawned() -> None:
    uow_unspawned = SimpleNamespace(
        orchestration_stage_events=SimpleNamespace(
            list_by_run=lambda _run_id: [
                SimpleNamespace(
                    event_type="STAGE_INVOCATION_STARTED",
                    evidence_references={"attempt_id": "att-1", "claim_key": "c1"},
                )
            ]
        ),
        recovery_claims=SimpleNamespace(get_by_claim_key=lambda _k: None),
    )
    assert NativeOrchestrationCoordinator._review_attempt_never_started_process(
        uow_unspawned, "run-1", {"status": "dispatched", "attempt_id": "att-1"}
    ) is True

    uow_spawned = SimpleNamespace(
        orchestration_stage_events=SimpleNamespace(
            list_by_run=lambda _run_id: [
                SimpleNamespace(
                    event_type="STAGE_INVOCATION_STARTED",
                    evidence_references={"attempt_id": "att-1", "claim_key": "c1"},
                ),
                SimpleNamespace(
                    event_type="STAGE_INVOCATION_PROCESS_STARTED",
                    evidence_references={"attempt_id": "att-1"},
                ),
            ]
        ),
        recovery_claims=SimpleNamespace(get_by_claim_key=lambda _k: None),
    )
    assert NativeOrchestrationCoordinator._review_attempt_never_started_process(
        uow_spawned, "run-1", {"status": "dispatched", "attempt_id": "att-1"}
    ) is False

