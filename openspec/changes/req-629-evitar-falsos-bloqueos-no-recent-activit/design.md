# Design

## Context

La normalización se inicia desde `orchestration_coordinator.py` antes de Explore y el censo actual muestra que el coordinador ya dispone de `StageInvocation`, `STAGE_INVOCATION_STARTED`, `STAGE_INVOCATION_PROCESS_STARTED`, `process_identity()` y `process_identity_state()`. El Watchdog ya reconstruye invocaciones pendientes desde esos eventos y consulta la identidad registrada. La brecha es que esta ruta concreta puede llamar al agente mientras el Run aún se observa como `ADMITTED`, dejando `attempt_id` y proceso ausentes para la observación.

El contrato exige PostgreSQL como estado durable mínimo, reanudación idempotente, una única autoridad de transición y fail-closed ante identidad o ausencia no probadas. Las specs de este Change son los contratos observables; la motivación está en `proposal.md`.

## Goals / Non-Goals

**Goals:**

- Hacer que la normalización pre-Explore sea una invocación durable de `PREPARING_EXECUTION` antes de ejecutar trabajo del agente.
- Registrar y correlacionar `attempt_id` y `process_identity` con los eventos de etapa existentes.
- Hacer que el Watchdog reconozca `ALIVE`, `GONE` y `UNKNOWN` usando la identidad existente y no emita `no_recent_activity` durante una transición viva o no probada.
- Mantener idempotencia, identidad de candidato, claim/fencing, checkpoint y evidencia de diagnóstico sin nuevas entidades.
- Cerrar los dos registros concretos de Mejora Continua con el endpoint/repositorio existente después de verificar el comportamiento.

**Non-Goals:**

- No crear tablas, migraciones, estados de ciclo de vida, scheduler, watchdog alternativo ni nueva fuente de actividad.
- No cambiar la semántica de normalización Gherkin, la autoridad de GitHub, Explore, OpenSpec, los gates humanos ni el despliegue.
- No resolver automáticamente decisiones de negocio ni cerrar sugerencias distintas de las dos identificadas por el Issue.

## Decisions

### 1. Reusar la invocación de etapa existente

La ruta de normalización se encuadrará con la misma autoridad de invocación que ya registra inicio, proceso, terminalización, claim y recuperación. Se elegirá `PREPARING_EXECUTION` como etapa observable cuando el Run esté en `ADMITTED`; si el flujo ya está en esa etapa, se reutilizará su claim/contexto en lugar de abrir una saga paralela. Antes de la llamada al agente se debe persistir el inicio y, al crear el subprocess, el evento de proceso con el `attempt_id` correlacionado.

Alternativas descartadas: mantener `ADMITTED` y añadir un heartbeat ad hoc (duplicaría la autoridad de actividad), crear un estado `NORMALIZING` (violaría el alcance y añadiría estado), o hacer que el Watchdog infiera vida por tiempo (no prueba identidad ni ausencia).

### 2. Clasificar la observación por identidad registrada

`WatchdogObservationService.observe()` conservará su contrato read-only y utilizará el evento de proceso asociado al intento pendiente. `ALIVE` impide la clasificación `no_recent_activity`; `GONE` demuestra ausencia y queda disponible para la ruta canónica de huérfano; `UNKNOWN` o identidad faltante no habilita una escalada por ausencia durante la transición inicial. La regla se aplica solo al intento/etapa/candidato observados, sin afectar Runs no relacionados.

Alternativa descartada: tratar cualquier Run viejo como huérfano sin una identidad registrada; eso reproduce el falso bloqueo del Issue #629 y contradice el fail-closed.

### 3. Mantener la persistencia y el cierre de Mejora Continua existentes

No se modifica el modelo `watchdog_diagnoses`. La verificación de los dos registros usará la consulta/repositorio y el endpoint actual de actualización de `suggestion_status`, con una transición idempotente a `converted` después del fix. La evidencia de cierre debe incluir los IDs y el resultado observado, no una mutación directa ni una nueva ruta administrativa.

### 4. Pruebas enfocadas y evidencia real

Las regresiones unitarias se añadirán a `tests/test_watchdog_service.py` y `tests/test_watchdog_auto_recovery.py`, cubriendo proceso vivo, proceso gone y transición sin prueba de ausencia. La prueba de coordinación debe comprobar los eventos y su orden alrededor de la invocación; si el entorno permite integración PostgreSQL, se ejecutará solo el caso pertinente, nunca una suite global. Los mocks de identidad solo podrán representar estados explícitos para unit tests; no se presentarán como E2E.

## Risks / Trade-offs

- [Risk] Cambiar la etapa visible durante la normalización puede interactuar con reanudación o claims existentes → Mitigation: conservar el mismo Run, candidate, worktree y claim; verificar la secuencia de eventos y las rutas de retry antes de continuar a Explore.
- [Risk] Una identidad de proceso no disponible puede prolongar una observación → Mitigation: fail-closed, preservar evidencia y dejar la decisión a la autoridad de recovery; no convertir incertidumbre en `GONE`.
- [Risk] Una corrección demasiado amplia del Watchdog podría ocultar huérfanos reales → Mitigation: limitar la excepción a invocaciones correlacionadas de la etapa y exigir `process_identity`/estado observable.
- [Risk] Los registros históricos pueden no tener identidad de proceso → Mitigation: no reescribir diagnósticos; el cambio solo afecta nuevas invocaciones y el cierre explícito de los dos registros del Issue.

## Migration Plan

1. Implementar la ruta de invocación y la observación usando eventos, modelos, repositorios y comprobaciones existentes; no requiere migración de esquema.
2. Ejecutar las pruebas enfocadas y la integración pertinente, verificando invocación, resultado y efectos sobre el Run/diagnóstico.
3. Verificar el fix en el candidato mediante las pruebas enfocadas (`tests/test_watchdog_service.py`, `tests/test_watchdog_auto_recovery.py`); el cierre operativo de Mejora Continua en la BD productiva es una acción operativa fuera del sandbox read-only de Verify.
4. Si la verificación falla, conservar el candidato y no cambiar esos registros; rollback consiste en revertir el commit del Change, sin deshacer migraciones porque no se crea ninguna.

## Removal Ledger

| Campo | Registro |
|---|---|
| Replaced behavior | Normalización pre-Explore no observable como invocación/proceso durante `ADMITTED`. |
| Old entrypoints/writers | Rama de `_normalize_request_before_explore(...)` que llama al agente sin la evidencia de etapa/proceso requerida. |
| Reachability/consumers | Coordinador, eventos de etapa, `WatchdogObservationService`, recuperación por invocación y tests de normalización/Watchdog. |
| Migration / historical owners | Se conservan Runs, `watchdog_diagnoses`, eventos, claims, checkpoints y diagnósticos históricos; no se borran migraciones ni evidencia. |
| New authority | La invocación `PREPARING_EXECUTION` y los eventos/identidad existentes, verificados por Watchdog y recovery canónicos. |
| Actions | MODIFY la ruta vieja; RETAIN los mecanismos de etapa, proceso, persistencia y recuperación existentes. |
| Evidence | Búsqueda estática de consumidores, tests enfocados, orden observable de eventos, estado `ALIVE`/`GONE` y consulta final de los dos diagnósticos. |
| Final state | Una sola ruta alcanzable para normalización pre-Explore, sin writer paralelo, estado nuevo ni fallback silencioso. |
