"""Focused contract tests for verified, durable provider cost settlement."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import text

from minime.services.budget_service import ObservedCost, ObservedCostSettlementService
from minime.services.opencode_adapter import extract_execution_usage
from tests.cost_postgres_support import postgres_cost_context


class Ledger:
    def __init__(self):
        self.entries = []

    def get_by_usage_identity(self, identity):
        return next((entry for entry in self.entries if entry.usage_identity == identity), None)

    def save(self, entry):
        self.entries.append(entry)


class Uow:
    def __init__(self):
        self.budget_ledger = Ledger()


def observed(**overrides):
    values = dict(
        project_id="project-1",
        job_id="job-1",
        change_id="change-1",
        provider="OpenRouter",
        model="openrouter/deepseek/deepseek-r1",
        amount_usd=Decimal("0.120001"),
        usage_identity="provider-invocation-1",
        observed_at=datetime(2026, 11, 23, 12, 0, tzinfo=UTC),
        source="openrouter-response",
    )
    values.update(overrides)
    return ObservedCost(**values)


@pytest.mark.parametrize(
    "change",
    [
        {"amount_usd": None},
        {"observed_at": datetime(2026, 11, 23, 12, 0)},
        {"provider": "unknown-provider"},
        {"amount_usd": Decimal("0")},
    ],
)
def test_settlement_rejects_incomplete_or_synthetic_evidence(change):
    with pytest.raises(ValueError):
        ObservedCostSettlementService(Uow()).settle(observed(**change))


def test_settlement_is_idempotent_and_preserves_precision():
    uow = Uow()
    service = ObservedCostSettlementService(uow)
    first = service.settle(observed())
    second = service.settle(observed())

    assert second.entry_id == first.entry_id
    assert len(uow.budget_ledger.entries) == 1
    assert first.amount_usd == Decimal("0.120001")
    assert first.observed_at == datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize("provider", ["codex", "deepseek", "openrouter"])
def test_settlement_accepts_only_explicitly_admitted_provider_names(provider):
    entry = ObservedCostSettlementService(Uow()).settle(observed(provider=provider))

    assert entry.provider == provider


def test_provider_output_is_extracted_and_settled_in_real_postgresql():
    events = (
        '{"type":"step_finish","sessionID":"pg-session-1",'
        '"part":{"tokens":{"input":120,"output":30},'
        '"cost":0.0042,"model":"openrouter/deepseek/deepseek-r1"},'
        '"timestamp":"2026-11-28T10:00:00Z"}',
    )
    usage = extract_execution_usage(
        events,
        provider="openrouter",
        identity_parts=("pg-run-1", "pg-attempt-1"),
    )

    with postgres_cost_context() as (session, uow, project_id, job_id):
        observed = ObservedCost(
            project_id=project_id,
            job_id=job_id,
            change_id="cost-e2e",
            provider=usage["cost_provider"],
            model=usage["cost_model"],
            amount_usd=usage["observed_cost_usd"],
            usage_identity=usage["usage_identity"],
            observed_at=usage["observed_at"],
            source=usage["cost_source"],
            prompt_tokens=usage["input_tokens"],
            completion_tokens=usage["output_tokens"],
            total_tokens=usage["total_tokens"],
        )
        service = ObservedCostSettlementService(uow)
        first = service.settle(observed)
        uow.commit()
        second = service.settle(observed)
        uow.commit()

        persisted = session.execute(
            text(
                "SELECT provider, canonical_model_identity, prompt_tokens, "
                "completion_tokens, total_tokens, amount_usd "
                "FROM budget_ledger WHERE usage_identity = :usage_identity"
            ),
            {"usage_identity": usage["usage_identity"]},
        ).mappings().one()

        assert second.entry_id == first.entry_id
        assert persisted == {
            "provider": "openrouter",
            "canonical_model_identity": "openrouter/deepseek/deepseek-r1",
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "total_tokens": 150,
            "amount_usd": Decimal("0.004200"),
        }
