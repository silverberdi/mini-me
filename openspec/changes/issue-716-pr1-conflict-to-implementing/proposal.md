# Proposal

## Why

En el run `ce3be24c-95de-4277-bab6-40780a9ff274` (`multiplo#248`), el PR1 (`Pilopia/multiplo#256`) quedó en estado `mergeable: CONFLICTING` (`mergeStateStatus: DIRTY` / `mergeable: false`, `mergeable_state: "dirty"`) en GitHub tras un merge previo en `main`.

Mini me no detectó el conflicto ni desde `PR1_PENDING` ni desde el diagnóstico del Watchdog/SRE Unblocker: el run quedó detenido 630 s sin intentos activos (`attempt_id: null`, `job_log_count: 0`) y terminó escalando un gate humano genérico (`structural_improvement_required`), requiriendo intervención manual para algo resoluble por el implementador.

## What Changes

- Al evaluar un PR1 abierto en `PR1_PENDING`, consultar su estado `mergeable` / `mergeable_state` (`mergeStateStatus`) en GitHub antes de esperar indefinidamente por CI o intentar un merge condenado a fallar.
- Si PR1 presenta conflicto de fusión (`mergeable is False` o `"CONFLICTING"`, o `mergeable_state` / `mergeStateStatus` en `"dirty"` / `"DIRTY"`), no esperar al timeout de inactividad ni escalar un gate genérico por `attempt_id: null`: devolver automáticamente y de forma transaccional el run a `IMPLEMENTING` (respetando los límites de corrección configurados) con un hallazgo accionable en `pending_corrections` para sincronizar la rama candidata con `origin/<base_branch>`, resolver el conflicto y revalidar.
- En el diagnóstico del Watchdog/SRE Unblocker sobre `PR1_PENDING` cuando exista `pr1_number`, inspeccionar el estado de conflicto del PR en GitHub para evitar falsos `structural_improvement_required` por `attempt_id: null` y activar/informar la remediación hacia `IMPLEMENTING`.
- Cubrir la detección, transición transaccional, respeto de límites y diagnóstico con pruebas reales en `tests/` sin mocks que oculten firmas o contratos.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `openspec-orchestration-continuity`: detectar conflictos de fusión en `PR1_PENDING` y retornar automáticamente y de forma transaccional a `IMPLEMENTING` con contexto correctivo accionable, respetando el tope de correcciones.
- `run-stall-watchdog`: en diagnósticos sobre `PR1_PENDING` con `pr1_number`, consultar si PR1 está en conflicto (`CONFLICTING`/`DIRTY`) antes de clasificar `structural_improvement_required` por `attempt_id: null`.

## Impact

- Código afectado: `src/minime/services/orchestration_coordinator.py` (evaluación en `PR1_PENDING` y retorno transaccional a `IMPLEMENTING`), `src/minime/services/watchdog_service.py` (diagnóstico de `PR1_PENDING` con `pr1_number`), y reutilización del adaptador existente `src/minime/adapters/github.py`.
- Pruebas: nuevas pruebas en `tests/` cubriendo conflicto `CONFLICTING`/`DIRTY`, transición a `IMPLEMENTING` con `pending_corrections`, límite de reintentos/escalamiento, y diagnóstico de Watchdog.
- Sin cambios de esquema PostgreSQL ni migraciones Alembic (usa columnas/campos durables existentes en `orchestration_runs`, `orchestration_stage_events` y `stop_details`).
