from datetime import UTC, datetime
from decimal import Decimal

from minime.domain.models import BudgetLedgerEntry
from minime.services.dashboard_service import OperationsDashboardService
from tests.conftest import InMemoryPersistenceUnitOfWork


def test_cost_projection_includes_liquidated_codex_observation():
    uow = InMemoryPersistenceUnitOfWork()
    uow.budget_ledger.save(
        BudgetLedgerEntry(
            entry_id="codex-entry",
            project_id="project-1",
            job_id="job-1",
            change_id="change-1",
            provider="codex",
            billing_origin="codex",
            role="execution",
            canonical_model_identity="gpt-5-codex",
            amount_usd=Decimal("0.12"),
            entry_type="SETTLEMENT",
            usage_identity="usage:codex-1",
            source="codex-response",
            observed_at=datetime(2026, 11, 28, 10, 0, tzinfo=UTC),
            created_at=datetime(2026, 11, 28, 10, 0, tzinfo=UTC),
        )
    )

    payload = OperationsDashboardService(uow).get_cost_projection("project-1").model_dump()

    assert payload["status"] == "available"
    assert payload["providers"] == [
        {
            "provider": "codex",
            "label": "Codex",
            "amount_usd": "0.12",
            "models": [{"model": "gpt-5-codex", "amount_usd": "0.12"}],
        }
    ]
    assert payload["series"][0]["provider"] == "codex"

