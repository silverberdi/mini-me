# Design

## Context and boundary

El punto de entrada único es `scheduler_run_cmd` en `src/minime/cli/main.py`. #753/#785 ya proporcionan `DurableSequentialDispatcher`, claims por `project_id`, FIFO remoto en `RemoteRequestIntakeService` y deduplicación de Runs. El defecto de #816 está antes de esa autoridad: `_select_active_scheduler_projects` llama a `ProjectRotationSelector.choose()` cuando no hay Runs activos y solo filtra pausa cuando sí los hay.

## Decision

1. Mantener `ProjectRotationSelector.authorized_projects()` como filtro común de estado y autorización.
2. Hacer que `_select_active_scheduler_projects()` use ese filtro directamente, sin `choose()`, y ordene los proyectos de forma determinista. Devolver primero los ociosos y después los que ya tienen actividad.
3. No cambiar `ProjectRotationSelector.choose()`, `ProjectService`, `DurableSequentialDispatcher`, la intake remota ni las cuotas/respaldo de #798.
4. El worker seguirá cruzando la frontera posterior a la admisión mediante `_execute_request_in_fresh_session`; las pruebas controlarán esa frontera sin lanzar CLI de agente ni proveedor.

## Failure and idempotency

- `is_executor=false`, estado no activo, pausa efectiva o falta de binding se excluyen sin mutación.
- Si A no puede continuar, el scheduler conserva el Run y continúa evaluando B; no crea un segundo Run de A.
- Repetir el barrido sigue dependiendo de `RemoteRequestIntakeService` y del dispatcher durable, no de una cola en memoria nueva.

## Verification boundary

La prueba unitaria cubre la selección autorizada. La prueba de scheduler, acotada a los archivos de este Change, usa PostgreSQL de prueba aislada, dos proyectos/repositorios privados autorizados y un ejecutor controlado únicamente después de la admisión; verifica Runs y eventos desde una sesión nueva. No siembra Runs `ADMITTED` ni llama directamente al dispatcher para simular el resultado.
