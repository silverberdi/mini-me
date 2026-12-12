## Why

Un proceso de `IMPLEMENTING` puede desaparecer después de modificar el worktree y antes de registrar un resultado terminal. El Watchdog detecta el proceso huérfano, pero sin una recuperación aplicable el Run puede terminar bloqueado sin opciones y el operador pierde el avance parcial al cancelar.

## What Changes

- Definir una recuperación determinista para un proceso huérfano en `IMPLEMENTING` que conserve los cambios parciales mientras se comprueban la identidad del Run, el worktree y la evidencia disponible.
- Reutilizar la recuperación existente del Run y sus límites de intentos; cuando no se pueda reanudar con seguridad, presentar un gate humano vigente con opciones accionables para conservar y reanudar el worktree o detener/preservar el Run.
- Registrar la observación, la decisión y el resultado en los eventos existentes del Run, sin dejar `structural_improvement_required` sin opciones ni avanzar sin evidencia válida.

## Capabilities

### New Capabilities

### Modified Capabilities

- `run-stall-watchdog`: una detección de proceso huérfano en `IMPLEMENTING` con cambios parciales debe conservar evidencia y conducir a recuperación acotada o a un gate accionable.
- `run-autorecovery-and-autonomous-continuation`: la reanudación de `IMPLEMENTING` debe preservar el worktree parcial cuando la identidad esté verificada y mantener un gate humano cuando la evidencia no permita reanudar de forma segura.

## Impact

Áreas previstas: `src/minime/services/watchdog_service.py`, `src/minime/services/orchestration_coordinator.py`, la ruta existente de recuperación de Apply y la proyección actual de gates humanos. Se requiere verificación enfocada del caso `orphaned_stage_process` en `IMPLEMENTING`, con worktree limpio y con cambios parciales. Se conserva el almacenamiento actual de eventos del Run; no se anticipa migración de base de datos ni cambio de despliegue.
