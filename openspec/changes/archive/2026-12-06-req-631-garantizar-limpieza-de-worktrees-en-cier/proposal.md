# Proposal

## Why

Los cierres terminales ya solicitan la eliminación de los worktrees de ejecución y documentación, pero la ruta actual puede conservar en disco un worktree sucio cuando la eliminación limpia es rechazada por la política. Además, una ruta huérfana asociada a un Run terminal puede impedir la admisión siguiente por una identidad de Job antigua. El cambio garantiza que COMPLETED y CANCELLED liberen sus recursos sin arriesgar worktrees de Runs no terminales y que la admisión pueda podar únicamente huérfanos terminales verificables.

## What Changes

- Extender el ciclo de vida de `WorktreeManager` para ofrecer una limpieza terminal explícita y segura: cuando el Run ya es COMPLETED o CANCELLED, no existe otro Run activo para la ruta y la operación limpia es rechazada por suciedad o `POLICY_DENIED`, ejecutar la eliminación forzada autorizada, `git worktree prune` y actualizar la propiedad durable.
- Mantener la protección fail-closed para Runs activos, pausados o `NEEDS_HUMAN`: una evaluación de limpieza no podrá usar `--force` ni borrar un worktree sucio no terminal.
- Podar defensivamente, antes de crear o adoptar un worktree `request-*` o `doc-close-*`, una ruta previa cuyo propietario esté COMPLETED/CANCELLED o que no tenga Run activo asociado; conservar y rechazar rutas con propiedad activa, ambigua o no verificable.
- Reutilizar `WorktreeManager`, la autoridad de cierre COMPLETED de `orchestration_coordinator.py`, `RunCancellationService` y el registro durable existente; no añadir daemon, cron, tabla, estado operativo ni infraestructura paralela.
- Añadir pruebas enfocadas que observen invocaciones Git, eliminación en disco, `git worktree list`, poda, liberación de propiedad y preservación de worktrees sucios no terminales, incluyendo la adopción posterior con un Job ID nuevo.

## Capabilities

### New Capabilities

- None.

### Modified Capabilities

- `worktree-lifecycle`: cambiar los requisitos de limpieza terminal, protección de worktrees no terminales y poda defensiva al crear/adoptar.
- `autonomous-worktree-startup`: cambiar la admisión para retirar un worktree huérfano terminal verificable antes de crear o vincular el nuevo worktree.
- `run-cancellation`: cambiar el resultado de cancelación para completar la limpieza de un worktree sucio cuando la propiedad y el estado terminal lo permiten.
- `autonomous-post-merge-closure`: cambiar la limpieza posterior al cierre COMPLETED para no dejar residuos cuando la eliminación limpia es rechazada, manteniendo el cierre terminal independiente de la limpieza best-effort.

## Impact

- Código: `src/minime/services/worktree_manager.py`, `src/minime/services/orchestration_coordinator.py` y `src/minime/services/run_cancellation_service.py`.
- Persistencia: solo el registro existente `orchestration_worktree_ownerships`; no se requiere migración ni tabla nueva. Los SHAs, eventos y auditoría se conservan.
- Git: nuevas comprobaciones/operaciones controladas de `git worktree remove --force` y `git worktree prune`, limitadas al worktree administrado, su propietario y un Run terminal verificable.
- Pruebas: suites enfocadas de WorktreeManager, cierre COMPLETED, cancelación y admisión/adopción; no se amplía a una suite completa del repositorio.
