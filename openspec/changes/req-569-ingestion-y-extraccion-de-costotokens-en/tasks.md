# Tasks

## 1. Extraccion de tokens y costos en OpenCodeAdapter y ejecucion CLI

- [x] 1.1 Modificar OpenCodeAdapter para parsear las salidas y metadatos de sesion de OpenCode y OpenRouter/DeepSeek, extrayendo tokens de entrada, salida y costo observado en USD; verificar con prueba unitaria en tests/test_opencode_adapter.py.
- [x] 1.2 Actualizar el ensamblado de AgentExecutionResult para propagar observed_cost_usd, usage_identity determinista, observed_at, cost_provider y token counts; verificar con prueba en tests/test_agent_runner.py.

## 2. Liquidacion durable en budget_ledger y proyeccion en Dashboard

- [x] 2.1 Asegurar que ObservedCostSettlementService liquide de manera idempotente los registros observados para codex, openrouter y deepseek en PostgreSQL; verificar con prueba en tests/test_observed_cost_settlement.py.
- [x] 2.2 Verificar que OperationsDashboardService.get_cost_projection retorne status="available" y exponga las series de costos observados reales liquidados; verificar con prueba en tests/test_operations_dashboard_service.py.

## 3. Verificacion de integracion con persistencia real

- [x] 3.1 Ejecutar la suite de pruebas pertinente del Change (`pytest -q tests/test_opencode_adapter.py tests/test_agent_runner.py tests/test_observed_cost_settlement.py tests/test_operations_dashboard_service.py`) con código de salida 0; las pruebas de settlement/proyección usan `MINIME_TEST_DATABASE_URL` y recorren extracción de salida de proveedor → `ObservedCostSettlementService` → `budget_ledger` PostgreSQL → dashboard, incluyendo retry idempotente y sin insertar fixtures sintéticos en `budget_ledger`.
