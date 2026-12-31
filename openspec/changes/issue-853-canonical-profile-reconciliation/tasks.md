# Tasks

## 1. Reconciliación canónica, nativos y reglas de combinación

- [x] 1.1 Implementar el helper de reconciliación inequívoca de perfiles históricos y conservación incondicional de nativos (`codex`, `antigravity` sin depender de `provider_model_registry`) en `src/minime/services/provider_registry.py`, verificando con `uv run pytest tests/test_provider_model_registry.py`
- [x] 1.2 Actualizar `CliAgentRunner.for_project_profiles()` en `src/minime/services/agent_runner.py` separando el mapeo de capacidades canónicas (`thinker`/`implementer`/`reviewer`/`backup`) del rol de invocación CLI (`resolve_cli_invocation`), manteniendo guardias estrictas en `execution` y en `fallback` según el rol asumido, y verificar con `uv run pytest tests/test_provider_model_registry.py tests/test_provider_capability_routing.py`
- [x] 1.3 Actualizar `validate_independent_project_profiles()` en `src/minime/services/project_profile_independence.py` para exigir `independent_review` distinto del autor/ejecutor y `fallback` distinto de `execution`, permitiendo que `thinking` coincida con `execution` sin restricciones adicionales por proveedor/harness/familia, verificando con tests unitarios focalizados

## 2. Descubrimiento observable, API y admisión real

- [x] 2.1 Conciliar `refresh_administrative_provider_catalog` y `_validate_live_canonical_profiles` en `src/minime/api/app.py` para registrar solo evidencia real observable (`account_fingerprint` desde credencial real y `native_operations` desde skills OpenSpec verificadas) sin fabricar metadatos ni relajar guardias, verificando con `uv run pytest tests/test_provider_model_admin_api.py`
- [x] 2.2 Validar perfiles antes de aceptar en `POST /api/v1/projects/{project_id}/requests/run` y en la entrada real del scheduler en `src/minime/api/app.py`, verificando con pruebas focalizadas: (a) admisión válida persistida sin duplicados, (b) rechazo observable con rol y motivo exacto ante perfil inválido/desactivado, y (c) reproducción del fallo original con perfiles históricos mixtos

## 3. Selector frontend, persistencia/recarga y matriz parametrizada

- [x] 3.1 Actualizar `frontend/src/app/features/proyectos/proyectos.component.ts` para validar `fallback != execution` además de `independent_review != execution`, reflejar exactamente `provider_id`, `harness_id` y `route` elegidos sin mostrar modelos inutilizables, y verificar persistencia/recarga de los cuatro roles con tests focalizados de frontend si aplica
- [x] 3.2 Añadir suite focalizada parametrizada por los 4 roles × integraciones disponibles (`codex`, `antigravity`, `opencode`, `openrouter` vía OpenCode, `deepseek` vía OpenCode), cubriendo la combinación observada de `mini-me`, persistencia/recarga, modelos nuevos habilitados genéricamente, perfiles históricos e inválidos, permisos de revisión y fallback, ejecutando `uv run pytest tests/test_provider_model_registry.py tests/test_provider_capability_routing.py tests/test_provider_model_admin_api.py`

## 4. Eliminación de caché de catálogo, reconciliación de disponibilidad y guardado server-side

- [x] 4.1 Eliminar el caché TTL de 600s en `ProjectCatalogService.agent_catalog()` y `OpenCodeProviderAdapter.discover_account_capabilities()`, unificar `GET /api/v1/catalogs/agents` sobre filas `is_enabled=True` y `discovery_status="available"` de `provider_model_registry`, y en `refresh_administrative_provider_catalog` marcar modelos no observados como `discovery_status="unavailable"` (`model_not_observed`) sin borrar `is_enabled`, verificando con `uv run pytest tests/test_provider_model_admin_api.py tests/test_issue_853_canonical_profiles.py`
- [x] 4.2 Reconciliar `account_fingerprint` server-side en `reconcile_canonical_profile()` cuando el payload de creación/edición lo omite (`explicit_account is None`), manteniendo rechazo estricto ante discrepancias, verificando con `uv run pytest tests/test_issue_853_canonical_profiles.py tests/test_provider_model_registry.py`
- [x] 4.3 Actualizar `frontend/src/app/features/proyectos/proyectos.component.ts` para recargar `loadAgentsCatalog()` en `openCreateModal()`, `openEditModal()` y ante cambios reactivos de `providers` sin sustituir selecciones persistidas, y agregar pruebas focalizadas de API + UI para lista completa habilitada/disponible (incluyendo MiMo), refresco sin TTL, nativos independientes y guardar/recargar perfiles mixtos
