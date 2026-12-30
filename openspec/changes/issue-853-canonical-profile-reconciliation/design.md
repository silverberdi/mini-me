# Design

## Context

Ver `proposal.md` para la motivación y el incidente reproducido en `#837`.
Actualmente:
- `CliAgentRunner.for_project_profiles` (`src/minime/services/agent_runner.py`) deriva `canonical_provider` desde `harness` cuando `provider_id` falta en perfiles históricos, y solo invoca `CanonicalProfileResolver` para `opencode` en `execution` y `fallback` (con `role="implementer"` y `required_operations=["apply", "verify"]`).
- `refresh_administrative_provider_catalog` (`src/minime/api/app.py`) clasifica modelos de OpenCode vía `classify_discovered_model` (`deepseek` -> `deepseek_direct`, `openrouter` -> `openrouter`, `opencode` -> `opencode_native`), pero no registra `account_fingerprint` ni `native_operations` observables.
- La admisión HTTP de runs (`POST /api/v1/projects/{project_id}/runs`) acepta `202` antes de validar los perfiles contra el catálogo, por lo que un error de `CliAgentRunner.for_project_profiles` termina en `Asynchronous run worker failed: ValueError` sin run ni evento persistido.

## Goals / Non-Goals

**Goals:**
- Reconciliar perfiles históricos sin `provider_id`, `harness_id` o `route` de forma inequívoca, idempotente y sin mutar otros proyectos ni habilitar modelos desactivados.
- Tratar uniformemente los cuatro roles (`thinking`, `execution`, `independent_review`, `fallback`) para integraciones nativas (`codex`, `antigravity`) y modelos habilitados en `provider_model_registry` (`opencode`, `openrouter` vía OpenCode, `deepseek` directo vía OpenCode, o modelos nuevos en esas integraciones).
- Preservar validaciones legítimas de ruta, habilitación, diagnóstico, capacidades de rol, cuenta y operaciones nativas sin fabricar metadatos.
- Reportar el rol afectado y el motivo exacto antes de aceptar un run cuando exista un perfil inválido.

**Non-Goals:**
- No crear un catálogo paralelo ni un motor de políticas nuevo.
- No introducir migraciones de esquema destructivas ni SQL manual en producción.
- No modificar el orden de admisión FIFO, ni ejecutar `#837` ni activar `#853` en el scheduler.

## Decisions

1. **Helper único de reconciliación canónica de perfiles (`provider_registry.py`)**:
   - Extraer una función compartida que resuelva `(provider_id, harness_id, route)` para un perfil de proyecto:
     - Si el harness normalizado es `codex`, `antigravity` o `agy`, conservar la identidad nativa (`codex` o `antigravity`, `route = raw.get("route") or "native"`) sin exigir entrada en `provider_model_registry` (salvo rechazo explícito si existe una entrada desactivada por el operador para ese modelo en el catálogo).
     - Si `provider_id` ya viene persistido, respetarlo sin reinterpretarlo.
     - Si falta `provider_id` en un perfil histórico de `opencode`, resolver inequívocamente mediante `classify_discovered_model("opencode", model_id)` y verificar coincidencia única en `provider_model_repository`. Si es ambiguo o ausente, lanzar `ValueError` con el rol afectado y la causa.
   - *Alternativa descartada:* parchear solo `agent_runner.py` con `if/elif` por nombre de modelo (`deepseek-flash`). Rechazada porque viola OCP/DRY y rompería con cualquier modelo nuevo habilitado en Administración de Modelos.

2. **Resolución uniforme de los cuatro roles en `CliAgentRunner.for_project_profiles`**:
   - Mapear los cuatro roles de perfil a los roles canónicos de `ROLE_CAPABILITIES`: `thinking -> thinker`, `execution -> implementer`, `independent_review -> reviewer`, `fallback -> backup`.
   - Aplicar `CanonicalProfileResolver` a cualquiera de los cuatro roles cuando el perfil no es nativo (`codex`/`antigravity`) y `provider_model_repository` está disponible.
   - Conservar la validación estricta de `required_operations` (`["apply", "verify"]`) en `execution` cuando el perfil o la fila del catálogo declaran evidencia nativa (`account_fingerprint` o `native_operations`), mientras los perfiles históricos sin esos campos heredados validan existencia, `is_enabled`, `discovery_status`, `diagnostic_code`, `ROLE_CAPABILITIES` y `model_route` sin exigir metadatos que nunca fueron persistidos en F2.
   - *Alternativa descartada:* relajar o eliminar la verificación de `account_fingerprint`/`native_operations` en `CanonicalProfileResolver`. Rechazada porque eliminaría protecciones legítimas ya probadas en `test_provider_model_registry.py` y `test_provider_capability_routing.py`.

3. **Descubrimiento observable en `refresh_administrative_provider_catalog` (`app.py`)**:
   - Al descubrir modelos por `SafeCliHarness("opencode", ...)`, consultar la configuración del proveedor clasificado (`config.providers.get(provider_id)` o `opencode`) para adjuntar `account_fingerprint` solo cuando exista una credencial real en el entorno (`effective_account_fingerprint`), y `native_operations` solo cuando las skills nativas OpenSpec de OpenCode estén realmente verificadas en el runtime. Nunca fabricar valores sintéticos.

4. **Validación temprana en admisión de runs (`app.py`)**:
   - Validar `CliAgentRunner.for_project_profiles(project.agent_profiles, ...)` antes de responder `202 Accepted` en la admisión manual y en el path de despacho del scheduler, devolviendo error explícito con rol y causa en caso de fallo (sin `202` silencioso ni eventos ficticios).

## Risks / Trade-offs

- [Perfiles de `execution` en OpenCode sin `account_fingerprint` en BD] → Validar `model_route`, `is_enabled`, `discovery_status`, `diagnostic_code` y `file_edit`/`workflow`, y aplicar verificación estricta de `account_fingerprint`/`native_operations` siempre que el perfil o el catálogo los declaren.
- [Regresión en tests existentes de `CanonicalProfileResolver`] → Mantener intacta la firma y las excepciones de `CanonicalProfileResolver.resolve()` y verificar con la suite focalizada desde el inicio.
