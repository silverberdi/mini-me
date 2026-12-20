# Design

## Context

`src/minime/adapters/github.py` ya consulta el endpoint REST de PR (`get_pull_request_state` / `get_pull_request`) y expone `mergeable`, `mergeable_state` y `base_branch` en `ExternalActionResult.data`.
Sin embargo, `NativeOrchestrationCoordinator` en `PR1_PENDING` (`src/minime/services/orchestration_coordinator.py`) solo espera `_required_project_ci_before_merge(...)` y luego invoca `merge_pull_request(...)`:
- Cuando `main` avanza y PR1 queda `mergeable: false` / `mergeable_state: "dirty"` (equivalente a GraphQL `CONFLICTING` / `DIRTY`), GitHub no ejecuta o no completa checks de mergeability y el run queda esperando en `PR1_PENDING` sin `attempt_id`.
- `WatchdogService` (`src/minime/services/watchdog_service.py`) al observar `attempt_id is None` en `PR1_PENDING` tras el umbral de inactividad lo clasifica como `structural_improvement_required` en lugar de identificar el conflicto de fusión.

## Goals / Non-Goals

- **Goals:**
  - Detectar `CONFLICTING` / `DIRTY` / `mergeable is False` en `PR1_PENDING` de forma determinista usando la lectura existente del PR en GitHub.
  - Devolver el run transaccionalmente a `IMPLEMENTING` con un hallazgo accionable en `stop_details["pending_corrections"]` (mismo mecanismo ya consumido por `APPLY` para corregir hallazgos), respetando los límites de corrección configurados.
  - Evitar que `WatchdogService` escale `structural_improvement_required` por `attempt_id: None` cuando `pr1_number` esté en conflicto.
- **Non-Goals:**
  - No resolver conflictos automáticamente desde el coordinador fuera de `IMPLEMENTING`.
  - No modificar el esquema de PostgreSQL ni añadir nuevos estados de `OrchestrationStage`.

## Decisions

1. **Normalización única de conflicto PR1:**
   Un helper pequeño y puro `_is_pr_conflicting(pr_data: dict[str, Any]) -> bool` evalúa:
   - `pr_data.get("mergeable") is False` o `str(pr_data.get("mergeable") or "").upper() == "CONFLICTING"`
   - o `str(pr_data.get("mergeable_state") or pr_data.get("mergeStateStatus") or "").upper() == "DIRTY"`
   Mientras `mergeable is None` / `"unknown"` se mantiene sin falsa alarma de conflicto.

2. **Retorno transaccional a `IMPLEMENTING` en `PR1_PENDING`:**
   En `PR1_PENDING` (antes de esperar CI o intentar `merge_pull_request`), consultar el estado del PR (`pr1_number`) mediante `github_adapter`. Si está en conflicto:
   - Verificar contador de correcciones (`pr1_conflict_retries` / `review_correction_rounds` contra el máximo configurado, p. ej. 2–3 rondas). Si se agota el límite, escalar limpiamente a `NEEDS_HUMAN`.
   - En caso contrario, persistir en `stop_details`:
     - `pending_corrections`: `[{"severity": "MAJOR", "location": f"PR #{pr1_number} ({head_branch} -> {base_branch})", "violated_requirement": "PR1 must merge cleanly into base branch without conflicts", "expected_correction": f"Sincroniza la rama candidata con origin/{base_branch} (git fetch origin {base_branch} && git merge/rebase origin/{base_branch}), resuelve los conflictos de fusión, ejecuta las pruebas pertinentes y revalida antes de reintentar PR1."}]`
     - `code_review = {"status": "changes_required", ...}` (para activar la ruta existente de corrección en `IMPLEMENTING` líneas 5906-5910)
   - Limpiar `required_project_ci_checks` obsoletos del SHA previo y transicionar vía `self._update_stage(uow, active_run, OrchestrationStage.IMPLEMENTING)` + `uow.commit()`.

3. **Diagnóstico de `WatchdogService` en `PR1_PENDING`:**
   Cuando `WatchdogService` evalúe un run en `PR1_PENDING` con `pr1_number` y `attempt_id is None`, si dispone de lector de PR en GitHub y detecta el mismo predicado de conflicto (`CONFLICTING`/`DIRTY`), registrar observación accionable (`pr1_merge_conflict`) / remediación en lugar de `structural_improvement_required`.
