# Tasks

## 1. Captura bounded de invocaciones nativas

- [x] 1.1 Censar y conectar la frontera común de `CliAgentRunner`/`AgentProcessConfinement` con el `JobLogRepositoryInterface` existente, manteniendo `job_id`, stream, timestamps, redacción y límites; verificar con pruebas unitarias que stdout/stderr se recortan y no contienen secretos.
- [ ] 1.2 Persistir extractos por lotes con flush periódico y flush final en éxito, fallo, cancelación e interrupción, sin streaming línea a línea ni locks durante I/O externo; verificar con pruebas enfocadas que cada resultado produce solo los registros esperados y que un cierre incompleto no duplica filas.
- [x] 1.3 Confirmar que la API y `WatchdogObservationService.observe()` consumen los nuevos registros sin cambios de autoridad ni tablas; verificar con `python -m pytest tests/test_watchdog_service.py tests/test_watchdog_api.py -k 'log or activity or observation'` y evidencia de lectura del extracto persistido.

## 2. Recuperación nativa de PROPOSING

- [x] 2.1 Implementar la observación previa del worktree para invocaciones huérfanas `PROPOSING` con `candidate_sha = null`, reutilizando el adaptador oficial `openspec validate <change> --strict --no-interactive` y conservando identidad de run, branch y worktree; verificar con pruebas enfocadas de recuperación que la validación se invoca antes del despacho.
- [ ] 2.2 Continuar sin regeneración completa cuando los artefactos canónicos existentes son completos y válidos, y enrutar por el workflow OpenSpec nativo cuando son incompletos o inválidos; verificar ambos caminos con `python -m pytest tests/test_native_propose_lifecycle.py tests/test_propose_validation_recovery.py -k 'orphan or recover or validate or existing'`.
- [x] 2.3 Comprobar que la recuperación inválida no fabrica Markdown/Python, no inicializa de nuevo un Change existente y no pierde cambios no atribuibles del worktree; verificar con asserts de invocaciones CLI, estado de archivos y resultado fail-closed en las pruebas de recuperación.

## 3. Evidencia de integración y cierre del Change

- [x] 3.1 Añadir o ajustar una prueba de integración PostgreSQL enfocada que observe la invocación, sus filas `job_logs`, la lectura por Watchdog/API y los efectos de recuperación; verificar con `python -m pytest tests/test_stage_invocation_lifecycle_postgres_e2e.py tests/test_watchdog_postgres_e2e.py -k 'job_log or proposing or recovery'` y exit code 0. Evidencia Apply: 1 passed, 10 deselected, exit code 0.
- [ ] 3.2 Ejecutar la suite enfocada completa del Change después de cualquier retiro o ajuste: `python -m pytest tests/test_agent_runner.py tests/test_native_propose_lifecycle.py tests/test_propose_validation_recovery.py tests/test_watchdog_service.py tests/test_watchdog_api.py`; conservar stdout/stderr, exit code y evidencia de filas/efectos observables.
- [x] 3.3 Validar los artefactos del Change con `openspec validate req-630-preservar-trazabilidad-de-ejecucion-job --strict --no-interactive` y verificar que el diff no introduce tablas, generadores OpenSpec ni writers duplicados; registrar el resultado CLI y el SHA candidato.
