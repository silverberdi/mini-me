# Proposal

## Why

La admisión y ejecución de runs para proyectos con perfiles persistidos (como el arranque del issue `#837` en `mini-me`) falla antes de persistir el run en `CliAgentRunner.for_project_profiles()` -> `CanonicalProfileResolver.resolve()` con `implementer: model is absent from provider catalog`. Esto ocurre porque los perfiles históricos que carecen de `provider_id`, `harness_id`, `route` y `account_fingerprint` derivan erróneamente `provider_id` desde el harness (`opencode` en lugar de `deepseek` u `openrouter`), la resolución canónica solo se aplica parcialmente a ciertos roles, y el descubrimiento de catálogo (`refresh_administrative_provider_catalog`) no concilia de forma consistente las capacidades/evidencia operativa de las rutas descubiertas bajo OpenCode.

## What Changes

- Reconciliar en `CliAgentRunner.for_project_profiles()` y en la validación de perfiles de proyecto la identidad canónica (`provider_id`, `harness_id`, `route`) de perfiles históricos y actuales para los cuatro roles (`thinking`, `execution`, `independent_review`, `fallback`), conservando las integraciones nativas (`codex`, `antigravity`) sin exigir filas artificiales en `provider_model_registry` y resolviendo modelos de integraciones externas habilitadas (OpenCode, OpenRouter vía OpenCode, DeepSeek directo vía OpenCode) sin confundir proveedor con harness.
- Conciliar en `CanonicalProfileResolver` y en el flujo de descubrimiento/administración de catálogo (`refresh_administrative_provider_catalog` y persistencia/edición de perfiles) la evidencia nativa de cuenta y operaciones (`native_operations`, `account_fingerprint`, `model_route`) de forma conservadora: verificar evidencia estricta cuando el catálogo o el perfil la declaran o la etapa lo exige, sin fabricar metadatos ni eliminar validaciones legítimas.
- Garantizar en la admisión de runs (`POST /api/v1/projects/{project_id}/runs` / scheduler / backlog) que los perfiles válidos se inicialicen sin error y que cualquier perfil inválido o ambiguo reporte de forma observable y accionable el rol y el motivo exacto antes de quedar en una aceptación sin efecto.

## Capabilities

### New Capabilities

<!-- Ninguna capacidad nueva; se corrige y reconcilia el comportamiento de las capacidades existentes. -->

### Modified Capabilities

- `provider-model-registry`: Reconciliación inequívoca de perfiles históricos sin campos canónicos contra el catálogo autorizado, resolución uniforme para los cuatro roles sin confundir proveedor con harness, y conciliación de evidencia nativa de ruta/cuenta/operaciones sin fabricar metadatos ni relajar rechazos legítimos.
- `project-agent-configuration`: Preservación de integraciones nativas (`codex`, `antigravity`) en los cuatro roles sin registros externos ficticios, disponibilidad uniforme de modelos habilitados en Administración de Modelos (OpenCode, OpenRouter vía OpenCode, DeepSeek vía OpenCode) en los cuatro roles, y reporte observable de rol y motivo ante perfiles inválidos en admisión.

## Impact

- Backend: `src/minime/services/agent_runner.py`, `src/minime/services/provider_registry.py`, `src/minime/api/app.py` (`_validate_live_canonical_profiles`, `refresh_administrative_provider_catalog`, admisión de runs), y servicios/adaptadores que persisten o leen `agent_profiles`.
- Frontend (si aplica al guardar/editar perfiles): `frontend/src/app/features/proyectos/proyectos.component.ts` para preservar `provider_id`, `harness_id`, `route` al guardar/editar sin alterar selecciones válidas.
- Pruebas: tests unitarios e integración focalizados en `tests/test_provider_model_registry.py`, `tests/test_provider_capability_routing.py` y pruebas de admisión/perfiles mixtos con los cuatro roles parametrizados.
- Fuera de alcance: no ejecutar o mezclar la entrega funcional de `#837`, no reabrir `#798`/`#718`/`#754`, no modificar producción manualmente, no activar el scheduler sobre `#853`.
