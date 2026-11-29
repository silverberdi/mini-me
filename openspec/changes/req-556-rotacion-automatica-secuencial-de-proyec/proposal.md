# Proposal

## Why

La admisión automática actual está centrada en un proyecto y puede volver a admitir trabajo del mismo proyecto al cerrar un run, por lo que no expresa una rueda justa entre varios proyectos autorizados ni una pausa diferida segura. El Issue #556 necesita una única selección central, durable y recuperable que preserve FIFO por proyecto, exclusión global y el progreso de runs en vuelo, además de hacer visible y operable esa autorización en Proyectos.

## What Changes

- Introducir selección Round Robin sobre proyectos habilitados mediante `execution_policy.is_executor`, ordenados circularmente por `project_id`, admitiendo como máximo un issue elegible por turno.
- Mantener GitHub como autoridad de trabajo y FIFO estricto por creación del issue con desempate por ID; omitir proyectos pausados, vacíos o bloqueados sin adelantar tickets posteriores.
- Integrar la selección en el CLI scheduler y retirar la admisión FIFO directa del cierre de `OrchestrationCoordinator`; el mismo coordinador, exclusión, capacidad, recuperación y `wakeup.wait(poll_interval)` seguirán siendo la autoridad.
- Persistir y recuperar la continuidad usando `orchestration_runs.created_at` para localizar el último proyecto ejecutado, sin tablas, cursores, columnas ni entidades nuevas de rotación.
- Permitir múltiples proyectos autorizados y conservar la exclusividad del ejecutor cuando la rotación global esté OFF; añadir el mínimo estado a la configuración operativa existente, OFF por defecto y sin habilitar proyectos adicionales durante la instalación/actualización.
- Aplicar pausa no interruptiva: una pausa solicitada durante un run queda pendiente, no cancela el trabajo, se vuelve efectiva antes de otra admisión y puede revocarse antes del cierre; al apagar ON, los demás participantes quedan pausados sin cancelar runs ni reactivarse automáticamente al volver a ON.
- Exponer en Proyectos el modo global, `is_executor`, run activo y transiciones diferidas; ofrecer el control directo de autorización y un único switch global en la cabecera, con respuesta confirmada o error real ante mutaciones rechazadas.
- Reubicar el detalle existente de cada proyecto desde el panel inferior a un diálogo modal reutilizando contenido, validaciones, acciones y permisos, con foco, teclado, desplazamiento interno y preservación de filtros/scroll/foco.
- Ampliar las pruebas pertinentes unitarias, PostgreSQL/E2E de scheduler, recuperación, exclusión, persistencia ON/OFF y Playwright del modal responsive; retirar rutas duplicadas de admisión o presentación que queden sustituidas.
- **BREAKING**: el cierre normal de un run ya no admite inmediatamente el siguiente issue del mismo proyecto; la siguiente admisión pasa por la rueda central, salvo el modo OFF con su ejecutor único.

## Capabilities

### New Capabilities

- `sequential-project-rotation`: selección Round Robin durable, pausas no interruptivas y modo global ON/OFF sobre la autoridad de ejecución existente.

### Modified Capabilities

- `scheduler-and-recovery-convergence`: la admisión y recuperación deben continuar desde la rueda central, respetando no concurrencia y último proyecto ejecutado.
- `remote-request-intake`: la admisión automática debe rechazar `is_executor=false` y mantener FIFO remoto por proyecto sin saltos.
- `project-registry`: la política de ejecución debe soportar múltiples autorizaciones y la mutación global persistida sin modificar la identidad/onboarding.
- `f5-projects-and-backlog`: Proyectos debe representar autorización, modo global, estado de run/transiciones y detalle en modal sin inventar confirmaciones.
- `ui-browser-e2e-verification`: ampliar la verificación auténtica de navegador para switch ON/OFF, autorización, modal responsive, errores y persistencia.

## Impact

- Backend: `src/minime/cli/main.py`, `src/minime/services/orchestration_coordinator.py`, `remote_request_intake.py`, `project_service.py`, `scheduler_wakeup.py`, modelos/repositorios de proyectos y configuración operativa existente.
- Persistencia: reutiliza `projects.execution_policy`, `orchestration_runs` y `deferred_transitions`; no añade tablas ni replica GitHub.
- Frontend: `frontend/src/app/features/proyectos/proyectos.component.ts`, modelos/servicios y pruebas existentes de proyectos, pausa y ejecución.
- Verificación: tests Python acotados a scheduler/intake/coordinación/continuidad y Playwright de Proyectos; los checks de build/test declarados se ejecutan en Apply/Verify por el ejecutor configurado.
- No incluye despliegue de proyectos gestionados, agentes concurrentes, ponderaciones/prioridades, nueva cola, feature-flag engine ni cambios al workflow nativo de OpenSpec.
