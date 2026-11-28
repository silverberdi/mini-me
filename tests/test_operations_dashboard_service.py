from tests.cost_postgres_support import postgres_cost_context
from minime.services.budget_service import ObservedCost, ObservedCostSettlementService
from minime.services.dashboard_service import OperationsDashboardService
from minime.services.opencode_adapter import extract_execution_usage


def test_cost_projection_reads_provider_settlement_from_real_postgresql():
    usage = extract_execution_usage(
        ('{"session_id":"dashboard-session","usage":{"input_tokens":10,'
         '"output_tokens":2,"total_tokens":12,"cost_usd":0.12,'
         '"model":"gpt-5-codex"}}',),
        provider="codex",
        identity_parts=("dashboard-run", "dashboard-attempt"),
    )

    with postgres_cost_context() as (_, uow, project_id, job_id):
        ObservedCostSettlementService(uow).settle(
            ObservedCost(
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
        )
        uow.commit()
        payload = OperationsDashboardService(uow).get_cost_projection(project_id).model_dump()

    assert payload["status"] == "available"
    assert payload["providers"] == [
        {
            "provider": "codex",
            "label": "Codex",
            "amount_usd": "0.120000",
            "models": [{"model": "gpt-5-codex", "amount_usd": "0.120000"}],
        }
    ]
    assert payload["series"][0]["provider"] == "codex"
