# Proposal

## Why

La admisión y ejecución de runs para proyectos con perfiles persistidos (como el arranque del issue `#837` en `mini-me` vía `POST /api/v1/projects/{project_id}/requests/run`) falla antes de persistir el run en `CliAgentRunner.for_project_profiles()` -> `CanonicalProfileResolver.resolve()` con `implementer: model is absent from provider catalog`. Esto ocurre porque los perfiles históricos que carecen de `provider_id`, `harness_id`, `route` y `account_fingerprint` derivan erróneamente `provider_id` desde el harness (`opencode` en lugar de `deepseek` u `openrouter`), la resolución canónica solo se aplica parcialmente a ciertos roles, y el descubrimiento de catálogo (`refresh_administrative_provider_catalog`) no concilia la evidencia real observable de cuenta y operaciones nativas para las rutas descubiertas bajo OpenCode.

## What Changes

- Reconciliar en `CliAgentRunner.for_project_profiles()` y en la validación de perfiles de proyecto la identidad canónica (`provider_id`, `harness_id`, `route`) de perfiles históricos y actuales para los cuatro roles (`thinking`, `execution`, `independent_review`, `fallback`):
  - Conservar las integraciones nativas (`codex`, `antigravity`) disponibles por defecto mediante su catálogo/CLI nativo, sin exigir ni supeditarlas a filas de `provider_model_registry`.
  - Permitir que todo modelo habilitado en Administración de Modelos vía integraciones soportadas (OpenCode, OpenRouter vía OpenCode, DeepSeek directo vía OpenCode) sea seleccionable y resoluble en cualquiera de los cuatro roles de forma genérica desde catálogo/ruta, sin listas fijas ni cambios por modelo, conservando las protecciones y capacidades de cada rol (incluido `fallback` respecto al rol que asuma).
- Conciliar en el descubrimiento y persistencia del catálogo (`refresh_administrative_provider_catalog` y rutas soportadas) la evidencia real observable (`model_route`, `account_fingerprint`, `native_operations`) sin fabricar metadatos ni relajar las guardias de `CanonicalProfileResolver` para Apply y Verify.
- Garantizar que el selector, la persistencia y la resolución reflejen exactamente la elección del operador, aplicando únicamente las restricciones de combinación del contrato: `independent_review` distinto del autor/ejecutor y `fallback` distinto del ejecutor (`thinking` puede coincidir con `execution`), sin restricciones adicionales por proveedor, harness o familia de modelos.
- Garantizar que `provider_model_registry` sea la única fuente de verdad para modelos externos en `GET /api/v1/catalogs/agents` sin caché ni TTL obsoleta (eliminando el TTL de 600s en backend y recargando el catálogo en Proyectos al abrir/editar y ante cambios de habilitación/refresco), reconciliando en `refresh_administrative_provider_catalog` los modelos que ya no se observan como `discovery_status="unavailable"` sin borrar `is_enabled`.
- Reconciliar `account_fingerprint` exclusivamente del lado servidor en `reconcile_canonical_profile` cuando el payload de creación/edición de Proyectos lo omita, manteniendo el rechazo estricto ante discrepancias o ausencia en catálogo.
- Validar perfiles en `POST /api/v1/projects/{project_id}/requests/run` y en la entrada del scheduler antes de aceptar/persistir el despacho, devolviendo el rol afectado y el motivo exacto cuando exista un perfil inválido, y materializando una admisión persistida sin duplicados cuando los perfiles sean válidos.

## Capabilities

### New Capabilities

<!-- Ninguna capacidad nueva; se corrige y reconcilia el comportamiento de las capacidades existentes. -->

### Modified Capabilities

- `provider-model-registry`: Reconciliación inequívoca de perfiles históricos contra el catálogo autorizado sin relajar guardias de cuenta/operaciones nativas, registro de evidencia real observable en descubrimiento sin fabricar metadatos, y resolución genérica de modelos habilitados en los cuatro roles.
- `project-agent-configuration`: Preservación incondicional de integraciones nativas (`codex`, `antigravity`) vía su catálogo nativo, reglas de combinación exactas (`independent_review` y `fallback` distintos del ejecutor, `thinking` libre de coincidir con `execution`, sin exclusiones adicionales por proveedor/familia), alineación selector-persistencia-resolución y reporte observable de rol y motivo en `POST /api/v1/projects/{project_id}/requests/run` y scheduler.

## Impact

- Backend: `src/minime/services/provider_registry.py`, `src/minime/services/agent_runner.py`, `src/minime/services/project_profile_independence.py`, `src/minime/api/app.py` (`_validate_live_canonical_profiles`, `refresh_administrative_provider_catalog`, `POST /api/v1/projects/{project_id}/requests/run`), y despacho del scheduler.
- Frontend: `frontend/src/app/features/proyectos/proyectos.component.ts` para reflejar exactamente la elección del operador (`provider_id`, `harness_id`, `route`), no mostrar modelos inutilizables y validar que `independent_review` y `fallback` no coincidan con `execution` sin restricciones adicionales por proveedor/familia.
- Pruebas: tests focalizados en `tests/test_provider_model_registry.py`, `tests/test_provider_capability_routing.py`, `tests/test_provider_model_admin_api.py` y pruebas de admisión real (`POST /api/v1/projects/{project_id}/requests/run` + scheduler), matriz parametrizada de los 4 roles × integraciones y persistencia/recarga.
- Fuera de alcance: no ejecutar o mezclar la entrega funcional de `#837`, no reabrir `#798`/`#718`/`#754`, no modificar producción manualmente, no activar el scheduler sobre `#853`.
