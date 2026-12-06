# Proposal

## Why

Las invocaciones nativas del runner no dejan actualmente un rastro ligero y durable en `job_logs`, aunque la API y el Watchdog ya consultan esa fuente; por ello los fallos, interrupciones y diagnósticos de recuperación pierden contexto observable. Además, la recuperación de un `PROPOSING` huérfano puede volver a generar una planificación válida en lugar de observar y reutilizar los artefactos OpenSpec que ya existen en el worktree.

Este Change preserva esa evidencia sin introducir otra tabla ni sustituir los workflows oficiales, y hace que la recuperación aproveche de forma idempotente el estado válido antes de consumir otra invocación.

## What Changes

- Capturar y persistir extractos acotados de stdout/stderr de cada invocación nativa al completar, fallar o ser interrumpida, usando la tabla existente `job_logs` y los límites/retención ya aplicables.
- Hacer que la evidencia persistida siga siendo consumible por la API y `WatchdogObservationService.observe()` con redacción de secretos y sin streaming línea a línea a PostgreSQL.
- Durante la recuperación de un `PROPOSING` huérfano sin `candidate_sha`, observar primero el worktree y ejecutar la validación nativa `openspec validate` antes de decidir la continuación.
- Reutilizar los artefactos existentes cuando estén completos y pasen la validación; si están incompletos o inválidos, continuar por el workflow nativo seguro sobre el mismo worktree sin generar artefactos desde Python ni perder el estado existente.
- Añadir pruebas enfocadas que demuestren captura en éxito/fallo/interrupción, visibilidad diagnóstica y las ramas de recuperación válida e inválida.

## Capabilities

### New Capabilities

Ninguna. El Change modifica capacidades OpenSpec existentes.

### Modified Capabilities

- `pipeline-observability`: el log consultable de un job debe incluir extractos persistidos de invocaciones nativas, con límites, redacción y disponibilidad para diagnóstico.
- `openspec-native-propose`: la recuperación de un `PROPOSING` huérfano debe observar y validar primero los artefactos existentes, reutilizándolos cuando sean válidos y continuando de forma segura cuando no lo sean.

## Impact

- Backend: runner de agentes/subprocesos, unidad de trabajo y servicios de observabilidad/Watchdog, además de los callers de `api/app.py`.
- Persistencia: reutiliza `job_logs` y sus modelos/migraciones existentes; no crea tablas nuevas ni cambia la autoridad de PostgreSQL.
- Recuperación OpenSpec: adapta la convergencia del stage `PROPOSING` y el adaptador CLI nativo; no crea generadores, validadores semánticos ni sustitutos de OpenSpec.
- Pruebas: tests enfocados del runner, propuesta/recuperación y observabilidad, incluyendo evidencia de invocación, resultado y efecto observable. No hay cambios de UI, despliegue ni proveedor externo.
