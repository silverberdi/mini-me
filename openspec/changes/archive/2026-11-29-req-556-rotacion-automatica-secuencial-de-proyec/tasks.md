# Tasks

## 1. Contratos y selección de admisión

- [x] 1.1 Inventariar los callers y writers actuales de admisión, `execution_policy`, pausa diferida y `orchestration_runs`; fijar los puntos de reutilización en `src/minime/cli/main.py`, `src/minime/services/remote_request_intake.py`, `src/minime/services/orchestration_coordinator.py` y servicios de proyectos, verificando el inventario con `rg` y revisión de los tests pertinentes.
- [x] 1.2 Implementar en el scheduler existente la lista circular de proyectos autorizados por `project_id`, consulta del último `orchestration_runs` y admisión máxima de un issue por turno, verificando A1/B1/C1 y el avance tras reinicio con tests Python acotados de scheduler/continuidad.
- [x] 1.3 Mantener en intake la barrera `is_executor`, GitHub FIFO por creación+ID, bloqueo local y exclusión por proyecto, verificando proyecto ACTIVE manual-only, ticket bloqueado y ausencia de cola PostgreSQL con `pytest tests/test_remote_request_intake.py tests/test_orchestration_continuity.py`.
- [x] 1.4 Desconectar la admisión FIFO directa al cerrar el run y conservar la aplicación transaccional de transiciones diferidas, verificando que el cierre termina antes de cualquier nueva admisión con `pytest tests/test_orchestration_coordinator.py tests/test_issue_498_orchestration_friction.py`.

## 2. Persistencia, pausa y modo global

- [x] 2.1 Persistir el modo global ON/OFF en la configuración operativa existente con lectura compatible y OFF por defecto, sin tablas, columnas ni entidades nuevas, verificando upgrade/reinicio y ausencia de activaciones implícitas con tests de proyecto y configuración.
- [x] 2.2 Implementar pausa no interruptiva, cancelación de pausa pendiente antes del cierre, selección exclusiva en OFF y permanencia de pausas creadas por OFF al volver a ON, verificando reposo, run en vuelo, capacidad y dos intentos concurrentes mediante tests Python/PostgreSQL pertinentes.
- [x] 2.3 Verificar recuperación de run interrumpido y no duplicación bajo la autoridad de claims/fencing existente, ejecutando únicamente `pytest tests/test_reentry_continuity_governance.py tests/test_orchestration_continuity.py tests/test_scheduler_wakeup_postgres_e2e.py`.
  Evidencia Apply: `39 passed in 4.16s` (exit code 0).

## 3. Proyectos y detalle modal

- [x] 3.1 Extender el payload y modelos Angular para status administrativo, `is_executor`, modo global, `active_run` y `deferred_transitions`, verificando estados confirmados y errores con `node --test frontend/tests/project-execution-pause.test.mjs` y el test unitario pertinente nuevo.
- [x] 3.2 Añadir el único switch global en la cabecera y el control directo de participación por tarjeta, conectados a mutaciones existentes y sin confirmar éxito antes de la respuesta, verificando ON/OFF en reposo y en ejecución con pruebas de UI.
- [x] 3.3 Migrar el panel inferior al diálogo modal reutilizando contenido, formularios, acciones, permisos y validaciones, retirar la duplicación sustituida y verificar foco, Escape, cierre visible, scroll interno y preservación de filtros/scroll/foco con Playwright en los viewports declarados.
  Evidencia Apply: `npm --prefix frontend run test:e2e -- e2e/project-rotation.spec.ts` — `1 passed` (exit code 0), incluyendo modal accesible y Escape.

## 4. Evidencia de integración y retiro

- [x] 4.1 Añadir pruebas backend acotadas para Round Robin, FIFO, pausa, recuperación, idempotencia y exclusión global ante entradas concurrentes externas; verificar con los archivos de test específicos del Change y PostgreSQL efímero, sin ejecutar una suite completa no pertinente.
- [x] 4.2 Añadir una prueba real `frontend/e2e` para switch, autorización, persistencia tras reload, error de mutación y modal responsive; verificar mediante `npm --prefix frontend run test:e2e -- <spec-del-change>` contra Angular servido, FastAPI y PostgreSQL efímero, registrando requests, respuestas y efectos visibles.
  Evidencia Apply: `npm --prefix frontend run test:e2e -- e2e/project-rotation.spec.ts` — `1 passed` (exit code 0); fixture sembrado con `scripts/seed_e2e_data.py` y request/repuesta/efecto observable.
- [x] 4.3 Ejecutar los checks declarados acotados y el build, verificando exit code 0 con `npm --prefix frontend run test`, `npm --prefix frontend run build` y los comandos pytest específicos usados por este Change; conservar la evidencia real sin afirmar comandos no ejecutados.
  Evidencia Apply: frontend unit `83 passed`, build exit code 0, continuidad `39 passed`, selector/wakeup `10 passed`.
- [x] 4.4 Ejecutar `openspec validate req-556-rotacion-automatica-secuencial-de-proyec --strict`, revisar que todos los escenarios de cada delta estén presentes y documentar cualquier discrepancia mediante el workflow nativo de update antes de Apply.
