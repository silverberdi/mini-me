# Design

## Context

Ver `proposal.md` para la motivación y el incidente reproducido en `#837` vía `POST /api/v1/projects/{project_id}/requests/run`.
Actualmente:
- `CliAgentRunner.for_project_profiles` (`src/minime/services/agent_runner.py`) deriva `canonical_provider` desde `harness` cuando `provider_id` falta en perfiles históricos, y solo invoca `CanonicalProfileResolver` para `opencode` en `execution` y `fallback` (usando `role="implementer"`).
- `refresh_administrative_provider_catalog` (`src/minime/api/app.py`) clasifica modelos de OpenCode vía `classify_discovered_model` (`deepseek` -> `deepseek_direct`, `openrouter` -> `openrouter`, `opencode` -> `opencode_native`), pero no adjunta la evidencia real observable de cuenta (`account_fingerprint`) ni de operaciones nativas (`native_operations`).
- `POST /api/v1/projects/{project_id}/requests/run` acepta `202` antes de validar los perfiles contra el catálogo, por lo que un error de `CliAgentRunner.for_project_profiles` termina en `Asynchronous run worker failed: ValueError` sin run ni evento persistido.
- `validate_independent_project_profiles` (`src/minime/services/project_profile_independence.py`) y el selector de Proyectos aún no aplican la regla exacta de combinación (`fallback` distinto de `execution`, `thinking` libre de coincidir con `execution`).

## Goals / Non-Goals

**Goals:**
- Reconciliar perfiles históricos sin `provider_id`, `harness_id` o `route` de forma inequívoca e idempotente sin mutar otros proyectos ni habilitar modelos desactivados.
- Conservar `codex` y `antigravity` como integraciones nativas disponibles por defecto mediante su catálogo/CLI nativo, sin supeditarlas a filas de `provider_model_registry`.
- Resolver genéricamente todo modelo habilitado en Administración de Modelos en los cuatro roles (`thinking`, `execution`, `independent_review`, `fallback`), manteniendo intactas las guardias estrictas de `CanonicalProfileResolver` (identidad exacta proveedor/harness/modelo/ruta/cuenta y `native_operations` verificadas para Apply/Verify, y las guardias del rol que asuma `fallback`).
- Descubrir y registrar en el catálogo únicamente evidencia real observable, sin fabricar metadatos ni relajar guardias por ausencia de datos.
- Aplicar exactamente las reglas de combinación del operador en backend y frontend, y validar perfiles antes de aceptar en `POST /api/v1/projects/{project_id}/requests/run` y en el scheduler.

**Non-Goals:**
- No crear un catálogo paralelo, listas fijas de modelos ni un motor de políticas nuevo.
- No introducir migraciones de esquema destructivas ni SQL manual en producción.
- No modificar contratos de adaptadores CLI existentes (`resolve_cli_invocation`) innecesariamente.
- No modificar el orden FIFO, ni ejecutar `#837` ni activar `#853` en el scheduler.

## Decisions

1. **Helper único de reconciliación canónica de identidad (`provider_registry.py`)**:
   - Extraer una función compartida que resuelva `(provider_id, harness_id, route)` para un perfil:
     - Si el harness normalizado es `codex`, `antigravity` o `agy`, conservar la identidad nativa (`codex` o `antigravity`, `route = raw.get("route") or "native"`) verificada contra su catálogo/CLI nativo, **sin** consultar ni condicionar su disponibilidad a filas de `provider_model_registry`.
     - Si `provider_id` ya viene persistido, respetarlo exactamente sin reinterpretarlo.
     - Si falta `provider_id` en un perfil histórico de `opencode` (u otro harness de catálogo), resolver inequívocamente mediante `classify_discovered_model(harness, model_id)` y coincidencia única en `provider_model_repository`. Si es ambiguo o ausente, fallar cerrado con rol y motivo exacto.
   - *Alternativa descartada:* parchear solo `agent_runner.py` con condicionales por nombre de modelo. Rechazada por violar OCP/DRY.

2. **Separación de mapeo de capacidades canónicas vs rol de invocación CLI (`agent_runner.py`)**:
   - Mantener sin cambios el contrato de `resolve_cli_invocation(provider, invocation_role, ...)` (`implementer` para `thinking`/`execution`/`fallback`, `reviewer` para `independent_review`).
   - Separar explícitamente el mapeo hacia `CanonicalProfileResolver` (`ROLE_CAPABILITIES`): `{"thinking": "thinker", "execution": "implementer", "independent_review": "reviewer", "fallback": "backup"}`.
   - Para perfiles no nativos cuando `provider_model_repository` está presente, invocar `CanonicalProfileResolver` en los cuatro roles. Conservar la exigencia estricta de `required_operations=["apply", "verify"]`, `route` y `account_fingerprint` para `execution` (y para `fallback` cuando asuma ejecución/operaciones nativas), sin relajar guardias por ausencia de metadatos.
   - *Alternativa descartada:* relajar `required_operations` o `account_fingerprint` cuando un perfil legacy carezca de ellos. Rechazada porque debilitaría las guardias de `#823` (`provider-capability-routing` y `minime-provider-policy-guardian`).

3. **Evidencia real observable en `refresh_administrative_provider_catalog` y reconciliación de cuenta (`app.py`)**:
   - Al descubrir modelos vía `SafeCliHarness("opencode", ...)`, derivar `account_fingerprint` exclusivamente cuando exista una credencial real observable en el entorno para el proveedor clasificado (`effective_account_fingerprint(provider_cfg.api_key_env)`), y registrar `native_operations` (`["apply", "verify"]`) únicamente cuando la observación real del runtime/workspace verifique que el harness `opencode` tiene instaladas las integraciones nativas OpenSpec requeridas. Nunca fabricar hashes ni operaciones ficticias.
   - Cuando un perfil histórico carece de `account_fingerprint` pero el catálogo observado sí tiene la evidencia real verificada para esa ruta, la reconciliación explícita (al guardar/editar o en la migración/reconciliación controlada del perfil) vincula la identidad verificada; si falta evidencia real en el catálogo, falla cerrado con motivo accionable.

4. **Reglas de combinación del operador y alineación selector-persistencia-resolución**:
   - Actualizar `validate_independent_project_profiles` (`project_profile_independence.py`) y `proyectos.component.ts` para exigir únicamente:
     - `independent_review` distinto del autor/ejecutor (conservando independencia del Contrato Rector);
     - `fallback` distinto de `execution`;
     - `thinking` puede coincidir con `execution`; sin exclusiones adicionales por proveedor, harness o familia de modelos.
   - Asegurar que el selector solo muestre modelos utilizables y envíe/recargue exactamente `provider_id`, `harness_id`, `model_id`, `route` y `effort` elegidos.

5. **Validación temprana en `POST /api/v1/projects/{project_id}/requests/run` y scheduler (`app.py`, `cli/main.py`)**:
   - Validar `CliAgentRunner.for_project_profiles(project.agent_profiles, ...)` antes de responder `202 Accepted` en `POST /api/v1/projects/{project_id}/requests/run` y antes de despachar en `scheduler_run_cmd` (cuando `agent_profiles` esté configurado), devolviendo error HTTP/estado observable con el rol afectado y el motivo exacto.

6. **Eliminación de caché de catálogo y fuente única de verdad (`app.py`, `project_catalog_service.py`, `provider_adapter.py`, `proyectos.component.ts`)**:
   - Eliminar el TTL de 600s en `ProjectCatalogService.agent_catalog()` y `OpenCodeProviderAdapter.discover_account_capabilities()` para consultas de catálogo de selección, y en `GET /api/v1/catalogs/agents` (`only_enabled=True`) poblar `models` y `model_routes` de harnesses de registro (`opencode`, `ollama`, etc.) directamente desde las filas `is_enabled=True` y `discovery_status="available"` de `provider_model_registry`.
   - En `refresh_administrative_provider_catalog`, cuando `SafeCliHarness.inspect()` tiene éxito (`result.status == "available"`), marcar las filas `origin != "custom"` del `harness_id` que no aparecieron en `result.models` como `discovery_status="unavailable"`, `diagnostic_code="model_not_observed"`, sin modificar `is_enabled`.
   - En `reconcile_canonical_profile` (`provider_registry.py`), cuando un perfil de catálogo omite `account_fingerprint` (`explicit_account is None`), tomar el `account_fingerprint` observado de la fila autorizada en `provider_model_registry` (sin aceptar fingerprints arbitrarios ni silenciar discrepancias cuando sí viene uno).
   - En `proyectos.component.ts`, recargar `loadAgentsCatalog()` al abrir `openCreateModal()` y `openEditModal()` y ante eventos reactivos de `providers` sin sustituir selecciones persistidas.

## Risks / Trade-offs

- [Entorno sin credencial de proveedor en `os.environ` al refrescar catálogo] → `SafeCliHarness` ya reporta `credential_missing` si la env var configurada falta; si OpenCode usa configuración local sin env var declarada en `config.providers`, no se fabrica `account_fingerprint` y se reporta explícitamente la falta de evidencia de cuenta si se intenta usar para ejecución estricta.
- [Cambio de regla de `fallback != execution` en tests antiguos] → Verificar los tests existentes que reutilicen el mismo modelo en `execution` y `fallback` (como `test_runner_reuses_one_verified_identity_for_execution_profiles` en `test_provider_model_registry.py`, que prueba `CliAgentRunner.for_project_profiles` directamente, distinto de la validación de combinación en `project_profile_independence.py`).
