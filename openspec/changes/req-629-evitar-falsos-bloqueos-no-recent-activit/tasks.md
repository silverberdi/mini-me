# Tasks

## 1. Inventario y encuadre de la invocación

- [x] 1.1 Confirmar en `orchestration_coordinator.py` los consumidores y la ruta única de `_normalize_request_before_explore(...)`, y documentar en el diff que no se crea un estado, tabla ni scheduler paralelo; verificarlo con `rg` acotado a los símbolos del Change.
- [x] 1.2 Envolver la normalización pre-Explore con la invocación existente de `PREPARING_EXECUTION`, preservando Run, worktree, checkpoint, candidate y claim; verificar la secuencia durable `STAGE_INVOCATION_STARTED` antes de la llamada al agente.
- [x] 1.3 Registrar el `attempt_id` y la identidad del subproceso mediante `STAGE_INVOCATION_PROCESS_STARTED` antes de ejecutar la normalización, y conservar terminalización/reanudación idempotentes; verificar correlación de ambos eventos y ausencia de invocaciones duplicadas.

## 2. Observación Watchdog

- [x] 2.1 Ajustar la observación para que una identidad registrada en estado `ALIVE` no produzca `no_recent_activity`, aunque supere el umbral, y que `UNKNOWN`/ausencia no probada permanezca fail-closed durante la transición inicial; verificar con casos explícitos de `tests/test_watchdog_service.py`.
- [x] 2.2 Conservar la clasificación de ausencia probada para una identidad terminada (`GONE`) y su entrada a la recuperación canónica sin estados nuevos; verificar que el resultado incluya `child_process_state = GONE` y no modifique directamente el Run en `tests/test_watchdog_auto_recovery.py`.
- [x] 2.3 Revisar el alcance del cambio y retirar cualquier condición o test obsoleto que mantenga la ruta sin tracking, dejando una sola autoridad alcanzable; verificar con `rg` que no queden writers o fallback de normalización sin invocación.

## 3. Verificación enfocada y cierre de evidencia

- [x] 3.1 Ejecutar únicamente `python -m pytest tests/test_watchdog_service.py tests/test_watchdog_auto_recovery.py` y conservar el resultado, incluyendo los escenarios de proceso vivo, gone, unknown y transición inicial.
- [x] 3.2 Verificar en el candidato la invocación observable, su resultado y sus efectos sobre Run/diagnóstico mediante los tests pertinentes y la evidencia de eventos; no declarar éxito por mocks vacíos ni por una suite global.
- [ ] 3.3 Usar el endpoint/repositorio existente de Mejora Continua para actualizar únicamente `6958ae6718d34147b33df09b12f39a26` y `dbd82898979a4d12bf2efa3a459cc637` a `suggestion_status = 'converted'`, y comprobar después ambos IDs y estados en la lectura autoritativa. **Pendiente:** la base PostgreSQL de pruebas `minime_test` no contiene ninguno de los dos IDs, por lo que falta un entorno autorizado que permita observar la invocación, resultado y efecto persistido sin simular datos.
