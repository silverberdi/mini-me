# Design

## Context
See proposal.md - Why and specs/ delta requirements. Currently in OpenCodeAdapter and confined Codex CLI invocations, agent executions complete under Bubblewrap with observed_cost_usd=None, usage_identity=None and observed_at=None in AgentExecutionResult. As a consequence, orchestration_coordinator._settle_stage_cost finishes with status="UNSETTLED" and reason="provider_cost_not_observed", preventing real records in budget_ledger and leaving OperationsDashboardService.get_cost_projection with an empty cost graph.

## Goals / Non-Goals
**Goals:**
- Extract input, output, and total token usage, session identifiers, and observed monetary cost from real OpenCode and Codex outputs.
- Build deterministic, idempotent usage_identity keys for every invocation.
- Populate AgentExecutionResult with observed_cost_usd, usage_identity, observed_at, cost_provider, cost_model, and token counters.
- Settle observed spend transactionally and idempotently in budget_ledger for codex, deepseek, and openrouter providers.
- Provide real observed cost series in OperationsDashboardService.get_cost_projection with status="available".

**Non-Goals:**
- Injecting synthetic fixtures directly into budget_ledger or mocking AgentExecutionResult with manual amounts (violates Contrato Rector 2.1).
- Changing external pricing APIs or introducing unmonitored network queries.

## Decisions
1. **Extraction in Adapter Boundary**:
   - Parse execution stream, CLI response payloads, and session metadata inside OpenCodeAdapter and agent runner confinement.
   - Alternatives considered: manual seeding or synthetic fixtures in tests (rejected: violates Contrato Rector 2.1).
2. **Deterministic Usage Identity**:
   - Construct usage_identity using run ID, stage, provider, and session/attempt identity to ensure idempotent ledger insertion.
3. **Fail-Closed Settlement**:
   - If provider usage or cost cannot be observed or verified, retain UNSETTLED without fabricating zero or synthetic cost entries.

## Risks / Trade-offs
- [Risk] Provider format drift in CLI output -> [Mitigation] Implement resilient JSON and regex extractors covering OpenCode and Codex formats with robust fallback to UNSETTLED.
- [Risk] Ledger duplicate entries on orchestrator retry -> [Mitigation] Enforce database-level uniqueness and idempotent settlement in ObservedCostSettlementService.
