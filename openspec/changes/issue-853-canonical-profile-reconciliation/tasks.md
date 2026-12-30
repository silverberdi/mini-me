# Tasks

## 1. Reconciliación canónica y resolución uniforme de roles

- [ ] 1.1 Implementar la reconciliación inequívoca de perfiles históricos y la conservación de integraciones nativas (`codex`, `antigravity`) en `src/minime/services/provider_registry.py`, y verificar con `uv run pytest tests/test_provider_model_registry.py`
- [ ] 1.2 Actualizar `CliAgentRunner.for_project_profiles()` en `src/minime/services/agent_runner.py` para resolver los cuatro roles (`thinking`, `execution`, `independent_review`, `fallback`) uniformemente sin confundir proveedor con harness, y verificar con `uv run pytest tests/test_provider_model_registry.py tests/test_provider_capability_routing.py`

## 2. Descubrimiento de catálogo, validación en API y admisión observable

- [ ] 2.1 Conciliar `refresh_administrative_provider_catalog` y `_validate_live_canonical_profiles` en `src/minime/api/app.py` para preservar evidencia real observable sin fabricar metadatos y validar los cuatro roles de forma consistente, verificando con `uv run pytest tests/test_provider_model_admin_api.py`
- [ ] 2.2 Validar perfiles antes de aceptar la creación de runs en `src/minime/api/app.py` y en la entrada de admisión para reportar rol y motivo exacto ante perfiles inválidos/desactivados sin emitir `202` silencioso, verificando con tests focalizados de admisión

## 3. Cobertura parametrizada e integración focalizada

- [ ] 3.1 Añadir pruebas focalizadas parametrizadas por los cuatro roles y las integraciones soportadas (`codex`, `antigravity`, `opencode`, `openrouter` vía OpenCode, `deepseek` vía OpenCode), incluyendo la combinación observada de `mini-me`, modelos nuevos habilitados, perfiles históricos, identidad ambigua/inválida/desactivada, permisos de revisión y fallback, y ejecutar `uv run pytest tests/test_provider_model_registry.py tests/test_provider_capability_routing.py tests/test_provider_model_admin_api.py`
- [ ] 3.2 Verificar en el frontend (`frontend/src/app/features/proyectos/proyectos.component.ts`) que guardar/recargar preserva `provider_id`, `harness_id` y `route` para las combinaciones mixtas sin alterar selecciones existentes, ejecutando pruebas unitarias/E2E focalizadas si aplica
