## Why

Durante las invocaciones largas, Trabajo actual solo muestra duración de etapa y pulso de actividad, sin identificar la invocación que sigue abierta ni el proveedor/modelo que la ejecuta. El operador pierde visibilidad de la ejecución y debe inspeccionar procesos del servidor para distinguir una invocación activa de una espera, un gate o una ejecución terminada.

## What Changes

- Exponer desde la respuesta de supervisión existente la invocación vigente, con etapa, rol/agente, proveedor/modelo y hora real de inicio derivados de evidencia de invocación.
- Mostrar en Trabajo actual el proveedor/modelo y tiempo transcurrido desde el inicio persistido, actualizando ese tiempo en el cliente sin estimar progreso ni porcentajes.
- Presentar la remediación o recuperación de worktree más reciente cuando exista evidencia persistida y dejar de mostrar actividad en curso cuando la invocación finalice, el Run llegue a un gate o termine.
- Añadir rol, proveedor y modelo observados al evento durable de inicio de invocación existente cuando esa identidad esté disponible en el despacho; no crear tablas ni una segunda fuente de estado.
- Mantener los datos de evento y la UI limitados a los Run autenticados ya seleccionados; mostrar identidad como no disponible si el evento no la contiene.

## Capabilities

### New Capabilities

### Modified Capabilities

- `openspec-orchestration-continuity`: el evento de inicio durable de una invocación incorpora la identidad de ejecución disponible para que la proyección pueda señalar el actor/provider/model activo sin inferencias.
- `pwa-runs-and-pipeline-observability`: la API y Trabajo actual exponen y presentan la invocación activa, su duración medida desde el timestamp persistido y las remediaciones de worktree observadas, sin actividad ficticia para gates o Runs terminados.

## Impact

- API existente `GET /api/v1/projects/{project_id}/runs/{run_id}/watchdog` y su proyección desde `orchestration_stage_events`.
- Escritura de eventos `STAGE_INVOCATION_STARTED` y resolución de identidad de etapa en `src/minime/services/orchestration_coordinator.py`.
- Tipo de respuesta, refresco y panel Diagnóstico & Supervisión de `frontend/src/app/features/trabajo-actual/trabajo-actual.component.ts`.
- Pruebas enfocadas de proyección PostgreSQL/API, presentación de Trabajo actual y temporizador basado en inicio real. Sin cambios de esquema PostgreSQL ni despliegue productivo.
