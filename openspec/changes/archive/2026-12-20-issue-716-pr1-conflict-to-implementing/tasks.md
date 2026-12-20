# Tasks

## 1. Detección y retorno automático en `PR1_PENDING`

- [x] 1.1 Extraer un helper reutilizable para detectar conflicto de fusión en datos de PR de GitHub (`mergeable is False`, `"CONFLICTING"`, o `mergeable_state`/`mergeStateStatus == "DIRTY"`), ignorando estados `"unknown"`/`None`.
- [x] 1.2 En `NativeOrchestrationCoordinator` (`PR1_PENDING`), consultar el estado del PR (`pr1_number`) antes de esperar indefinidamente por CI o intentar `merge_pull_request`; si hay conflicto y hay presupuesto de correcciones disponible, actualizar `stop_details["pending_corrections"]` (instrucción de sincronizar con `origin/<base_branch>`, resolver conflicto y revalidar) y transicionar transaccionalmente a `IMPLEMENTING`.
- [x] 1.3 Cuando se agote el límite configurado de retornos por conflicto de PR1, escalar a `NEEDS_HUMAN` con diagnóstico claro en lugar de entrar en loop infinito.

## 2. Diagnóstico de Watchdog / SRE Unblocker

- [x] 2.1 En `WatchdogService`, cuando se evalúe `PR1_PENDING` con `pr1_number` y `attempt_id is None`, consultar el estado de conflicto del PR en GitHub (si el lector está disponible) y evitar clasificarlo como `structural_improvement_required`, reportando/activando el retorno por conflicto hacia `IMPLEMENTING`.

## 3. Pruebas y validación

- [x] 3.1 Añadir pruebas unitarias/de coordinación en `tests/test_pr1_conflict_recovery.py` cubriendo: PR1 `CONFLICTING`/`DIRTY` → retorno transaccional a `IMPLEMENTING` con `pending_corrections` y `origin/<base_branch>`, respeto del límite de reintentos (`NEEDS_HUMAN`), PR1 `unknown`/`clean` sin falso positivo, y diagnóstico Watchdog sin `structural_improvement_required`.
- [x] 3.2 Ejecutar verificación acotada al cambio: `.venv/bin/ruff check src/minime/services/orchestration_coordinator.py src/minime/services/watchdog_service.py tests/test_pr1_conflict_recovery.py`, `.venv/bin/pytest tests/test_pr1_conflict_recovery.py -q`, y `openspec validate issue-716-pr1-conflict-to-implementing --strict`.
