## Why

Los proyectos que cuentan con un ambiente de pruebas previo a producción necesitan que el candidato integrado por `PR1` se despliegue y supere sus pruebas E2E reales antes de ejecutar `Sync/Archive` y fusionar `PR2` (evento que el CI/CD del proyecto puede usar para promover a producción). Sin este gate, `mini me` cierra el ciclo documental inmediatamente tras `PR1`, y si las pruebas en staging fallan no existe un mecanismo trazable para devolver el caso a `IMPLEMENTING` ni para bloquear `PR2` de forma fail-closed.

## What Changes

- Añadir configuración optativa de ambiente de pruebas en `Project` (`deployment_preview` con indicador `enabled` y `e2e_check_name` con convención por defecto `e2e-staging` y override opcional), soportada en creación (`POST /api/v1/projects`), edición (`PATCH /api/v1/projects/{project_id}`) y en la UI de Proyectos.
- Introducir un gate E2E post-PR1 en la orquestación para proyectos con ambiente de pruebas habilitado: al confirmarse el merge de `PR1`, registrar `merge_commit_sha` y observar el Check Run requerido en GitHub exactamente para ese SHA.
- Registrar evidencia observable del gate (URL del check/ejecución, entorno, SHA y estado/conclusión).
- Avanzar a `DOC_CLOSING` (`Sync/Archive` y `PR2`) únicamente cuando el check E2E concluya `PASS` (`success`) para el SHA exacto.
- Cuando el check concluya `FAIL` verificable y existan intentos disponibles dentro de `max_correction_attempts`, devolver el Run a `IMPLEMENTING` desde `main` actualizado con la evidencia del fallo como contexto correctivo (`pending_corrections`) para generar un nuevo `PR1` correctivo.
- Mantener el caso bloqueado (`fail-closed`) con evidencia visible, sin iniciar `PR2` ni cerrar el Issue, cuando se agoten los intentos, el check no aparezca tras la ventana inicial, falle su consulta o exista discrepancia de SHA.
- Conservar sin cambios el flujo actual para proyectos sin ambiente de pruebas habilitado y mantener el despliegue fuera de `mini me`.

## Capabilities

### New Capabilities

### Modified Capabilities
- `project-registry`: Permitir declarar de forma optativa en creación y edición de proyecto si cuenta con ambiente de pruebas y el check E2E post-PR1 requerido.
- `two-phase-pr-and-closure`: Condicionar el paso de `PR1_MERGED` a `DOC_CLOSING` al resultado `PASS` del gate E2E sobre el `merge_commit_sha` de `PR1` en proyectos habilitados, con retorno acotado a `IMPLEMENTING` ante `FAIL` y bloqueo fail-closed ante fallos agotados o evidencia inválida.

## Impact

- Backend dominio/servicios: `src/minime/domain/models.py`, `src/minime/domain/enums.py`, `src/minime/services/project_service.py`, `src/minime/services/orchestration_coordinator.py`, `src/minime/cli/main.py`.
- Frontend: `frontend/src/app/features/proyectos/proyectos.component.ts` (formularios de creación y edición de proyecto).
- Pruebas: suites acotadas de `tests/` para registro/edición de proyectos y transición post-PR1 (`PASS`, `FAIL` -> `IMPLEMENTING`, `missing`/SHA mismatch fail-closed, deshabilitado) y build/tests frontend pertinentes.
