## ADDED Requirements

### Requirement: Observabilidad durable de errores de preflight del scheduler
Cuando el loop del scheduler capture una excepción antes de iniciar un `attempt_id` sobre un Run activo, el sistema SHALL persistir de forma acotada e idempotente (sin duplicar ruido en ticks repetidos con el mismo error) el detalle redactado en `stop_details.last_preflight_error` del Run, y `WatchdogService` SHALL incluirlo en `run_context`.

#### Scenario: Error repetitivo de preflight visible para Watchdog
- **WHEN** el scheduler falla en preflight para un Run activo antes de crear `attempt_id`
- **THEN** el Run conserva `stop_details.last_preflight_error` con el mensaje redactado y marca de tiempo, sin reescribir innecesariamente en cada tick idéntico, y Watchdog lo recibe en `evidence.run_context`

### Requirement: Semántica exacta de ausencia de proceso sin intento activo
Cuando no exista `attempt_id` ni invocación pendiente registrada para la etapa observada, `WatchdogService` SHALL reportar `child_process_state="NONE"` y `process_absence_proven=True`, evitando falsos positivos que pidan al operador confirmar si existe un proceso hijo en ejecución.

#### Scenario: Detención observada sin attempt_id activo
- **WHEN** Watchdog observa inactividad sobre un Run sin invocaciones pendientes y con `attempt_id=None`
- **THEN** la evidencia emitida incluye `child_process_state="NONE"` y `process_absence_proven=True`
