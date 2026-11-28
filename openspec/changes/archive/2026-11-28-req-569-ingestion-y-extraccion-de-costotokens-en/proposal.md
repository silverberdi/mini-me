# Proposal

## Why

Actualmente los agentes reales OpenCode y Codex CLI operan bajo confinamiento Bubblewrap y producen `observed_cost_usd=None`, `usage_identity=None` y `observed_at=None` en sus `AgentExecutionResult`. Como consecuencia, `orchestration_coordinator._settle_stage_cost` culmina con `status="UNSETTLED"` y `reason="provider_cost_not_observed"`, dejando `budget_ledger` sin transacciones liquidadas reales y el Dashboard de operaciones con la gráfica de costos vacía (`status="unavailable"` o sin datos observados). Este Change implementa la extracción autorizada y determinista de contadores de tokens (entrada, salida, total), metadatos de sesión/respuesta e importes en USD desde las salidas y metadatos reales de OpenCode y Codex, habilitando su liquidación atómica en `budget_ledger` y proyección en el Dashboard sin recurrir a seeding ni datos sintéticos.

## What Changes

- Extraer contadores de tokens (input, output, total), metadatos de respuesta/sesión y costos observados en `OpenCodeAdapter` y la ejecución confinada de Codex CLI (incluyendo proveedores como OpenRouter y DeepSeek).
- Calcular o inferir el importe monetario en USD según la tarifa reportada u observada del proveedor y construir un `usage_identity` determinista e idempotente para cada invocación.
- Asignar `observed_cost_usd`, `usage_identity`, `observed_at`, `cost_provider`, `cost_model` y métricas de tokens en `AgentExecutionResult`.
- Extender `ObservedCostSettlementService.settle` para admitir y liquidar de forma transaccional e idempotente invocaciones de proveedores reales `codex`, `deepseek` y `openrouter` en `budget_ledger`.
- Asegurar que `OperationsDashboardService.get_cost_projection` consulte y retorne las series de costos observados reales con `status="available"` a partir de los registros liquidados en `budget_ledger`.
- Verificar el flujo de extremo a extremo mediante pruebas pertinentes con persistencia real en PostgreSQL sin inyectar datos sintéticos prohibidos por el Contrato Rector 2.1.

## Capabilities

### New Capabilities

### Modified Capabilities

- `durable-cost-settlement`: liquidar invocaciones de agentes reales (OpenCode y Codex) con tokens y costos observados de proveedores de forma atómica e idempotente en `budget_ledger`.
- `opencode-cli-adapter`: extraer tokens de entrada/salida, metadatos de ejecución y costo monetario observado de las ejecuciones CLI de OpenCode bajo confinamiento.

## Impact

- Adaptadores: `OpenCodeAdapter` (`src/minime/services/opencode_adapter.py`), ejecución confinada en `agent_runner.py` / `agent_confinement.py`.
- Servicios: `ObservedCostSettlementService` (`src/minime/services/observed_cost_settlement_service.py`), `OperationsDashboardService` (`src/minime/services/operations_dashboard_service.py`) y `orchestration_coordinator.py`.
- Base de datos: Persistencia y deduplicación idempotente en la tabla `budget_ledger` sobre PostgreSQL.
- Verificación: Pruebas unitarias y de integración acotadas a los adaptadores, liquidación de costos y proyección en dashboard.
