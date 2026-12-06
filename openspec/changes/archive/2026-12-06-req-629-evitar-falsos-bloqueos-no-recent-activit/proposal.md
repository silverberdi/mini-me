# Proposal

## Why

La normalización previa a Explore invoca al agente de pensamiento mientras el Run puede seguir figurando en `ADMITTED`, sin dejar una invocación de etapa y una identidad de proceso observables. Por eso el Watchdog puede interpretar una normalización viva de más de tres minutos como `no_recent_activity`, como ocurrió en los dos diagnósticos de `pilopia-api` del Issue #629; el cambio debe cerrar esa brecha usando las autoridades de etapa y proceso ya existentes.

## What Changes

- Ejecutar la normalización pre-Explore bajo `PREPARING_EXECUTION`, o encuadrarla mediante los eventos existentes `STAGE_INVOCATION_STARTED` y `STAGE_INVOCATION_PROCESS_STARTED`, registrando `attempt_id` y `process_identity` del subproceso.
- Hacer que `WatchdogObservationService.observe()` considere `ALIVE` como actividad de proceso durante la transición inicial y no clasifique esa normalización como `no_recent_activity` mientras el proceso siga vivo o su ausencia no esté probada.
- Permitir que la observación de una identidad registrada y terminada distinga `GONE` de un Run huérfano, reutilizando la comprobación existente de identidad de proceso y sin introducir tablas, estados ni motores paralelos.
- Añadir pruebas unitarias enfocadas en `tests/test_watchdog_service.py` y `tests/test_watchdog_auto_recovery.py`, incluyendo proceso vivo, proceso terminado y transición inicial.
- Resolver mediante el flujo/endpoint existente de Mejora Continua los dos registros identificados por el Issue, dejándolos en `suggestion_status = 'converted'` una vez verificado el fix.

## Capabilities

### New Capabilities

<!-- No se introduce una capacidad independiente; se modifican dos contratos existentes. -->

### Modified Capabilities

- `request-normalization-and-communication`: la normalización previa a Explore debe ser observable como invocación de etapa con intento y proceso antes de continuar.
- `run-stall-watchdog`: la detección de inactividad debe considerar el proceso vivo registrado y probar su ausencia antes de emitir `no_recent_activity`.

## Impact

- Código de coordinación de `src/minime/services/orchestration_coordinator.py`, observación del Watchdog en `src/minime/services/watchdog_service.py` y sus consumidores de eventos/identidad de proceso.
- Persistencia y endpoint existentes de diagnósticos de Watchdog únicamente para consumir el cierre autorizado de sugerencias; no se requieren tablas, migraciones ni estados nuevos.
- Pruebas unitarias enfocadas en `tests/test_watchdog_service.py` y `tests/test_watchdog_auto_recovery.py`; cualquier prueba de integración necesaria debe demostrar la invocación y su efecto real y permanecer acotada al cambio.
- No cambia la autoridad de GitHub, OpenSpec, PostgreSQL, el scheduler ni el despliegue productivo.
