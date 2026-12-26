# Design: Rediseñar Mejora Continua con agrupación de patrones, AG Grid y tabs Pendientes/Gestionadas (#826)

## Decisiones clave
1. **Sin cambios de esquema DB ni nuevos endpoints**:
   - `/api/v1/admin/watchdog/diagnoses` ya devuelve todas las sugerencias persistidas con `project_id`, `root_cause`, `affected_component`, `stage`, `summary`, `improvement_suggestion`, `evidence`, `run_id`, `change_name`, `suggestion_status` y `created_at`.
   - `MejoraContinuaComponent` carga la lista filtrada por `projectFilter` (sin `status_filter` en la petición) para poder calcular los contadores exactos de ambos tabs (**Pendientes** y **Gestionadas**) y agrupar en cliente por `(project_id, root_cause, affected_component, suggestion_status)`.
2. **Consolidación por patrón y acciones grupales**:
   - Cada grupo (`SuggestionGroup`) conserva `items: WatchdogSuggestion[]` ordenados del más reciente al más antiguo, `count`, `latest` (elemento más reciente), `runIds` y `latestCreatedAt`.
   - Al hacer clic en **Copiar borrador**, se copia el borrador consolidado (incluyendo contexto de ocurrencias si `count > 1`) y, solo si `navigator.clipboard.writeText` tiene éxito, se llama `PATCH /api/v1/admin/watchdog/diagnoses/{id}/suggestion` con `{"status": "converted"}` para cada ítem del grupo. Si el portapapeles falla, todo el grupo permanece `pending`.
   - Al hacer clic en **Descartar**, se marca `discarded` en el backend para cada ítem del grupo y se actualiza la lista local.
3. **AG Grid (`minimeAgGridTheme`) + Tabs + Modal `<dialog>`**:
   - Reutiliza `minimeAgGridTheme` de `frontend/src/app/shared/ag-grid-theme.ts` con `pagination: true`, `paginationPageSize: 10`, `domLayout: 'autoHeight'`.
   - Columnas: `Patrón / Causa` (`root_cause`), `Resumen` (`summary`), `Componente` (`affected_component`), `Etapa` (`stage`), `Proyecto` (`project_id`), `Casos` (`count`), `Estado` (`Pendiente` / `Copiada como borrador` / `Descartada`), `Última observación` (`created_at`).
   - El clic en fila (`onRowClicked`) abre un `<dialog>` nativo con foco accesible, scroll interno, sugerencia completa, evidencia legible en JSON y tabla/lista de runs del grupo.
   - `MejoraContinuaComponent` pasa a `loadComponent` en `frontend/src/app/app.routes.ts` para no inflar el bundle inicial.
