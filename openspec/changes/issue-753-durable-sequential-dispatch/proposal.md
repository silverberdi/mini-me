# Proposal

## Why

El planificador actual acepta trabajo asíncrono, pero el coordinador sigue ejecutando la secuencia completa dentro de una llamada de fondo; el trabajo pendiente de una etapa no queda representado como una unidad durable que otro proceso pueda recuperar sin depender de una notificación o de la vida del proceso anterior. El Issue #753 necesita separar la decisión/entrega de una etapa de su ejecución, manteniendo el modo secuencial global heredado del #556 y haciendo observable la recuperación sin duplicar efectos externos.

## What Changes

- Introducir despacho durable por `run/etapa/intento`, con una toma atómica, propietario vigente, fencing y resultado monotónico antes y después de entregar la etapa al ejecutor.
- Persistir la espera de despacho, ejecución, recuperación, reconciliación y ambigüedad en los registros PostgreSQL existentes de Run, stage events, claims e intentos; incluir inicio, fin, espera observable, intento, identidad efectiva de recurso/modelo cuando exista, resultado y referencia de liquidación únicamente cuando haya evidencia.
- Separar el bucle del planificador de la espera por una llamada lenta del agente: el planificador entrega como máximo una etapa efectiva global, conserva FIFO y no habilita ejecución paralela.
- Recuperar pendientes al iniciar y en ciclos periódicos, usando `LISTEN/NOTIFY` solo como aviso; una reconexión o notificación perdida deberá converger leyendo PostgreSQL.
- Reconciliar PR, publicación, consumo u otros efectos externos observables antes de reintentar; si el proveedor no permite saber si aceptó la llamada, conservar el intento como ambiguo y no redispararlo automáticamente.
- Exponer en la API y en «Trabajo actual» el estado durable de la etapa (espera de despacho, activa, recuperación o reconciliada), su razón observable y la intervención requerida cuando realmente exista; reutilizar la proyección de Run y la reconexión SSE de #731.
- Mantener fuera de alcance la cola de tickets, el rediseño multiproyecto de UI, un runner nuevo, el modo paralelo, las políticas de costo productivas, el despliegue y cualquier promesa de entrega exactamente una vez de efectos externos.

## Capabilities

### New Capabilities

- `durable-sequential-dispatch`: despacho por etapa durable y recuperable que conserva exclusión secuencial, fencing, reconciliación de efectos externos y estados observables de Run.

### Modified Capabilities

Ninguna. Las capacidades existentes de scheduler/recuperación, operaciones y PWA ya contienen contratos que esta capability debe respetar; este Change añade la unidad durable de despacho que actualmente falta, sin reescribir esos requisitos.

## Impact

- Código afectado: coordinador nativo, servicio de scheduler/wake-up y recuperación, repositorios PostgreSQL de Runs/claims/intentos/eventos, proyección/API de supervisión y cliente PWA/SSE.
- Persistencia: reutilizar las tablas y contratos existentes cuando cubran la identidad; cualquier migración debe ser mínima, reversible y conservar datos históricos. No crear una cola duplicada de tickets.
- Verificación: pruebas PostgreSQL acotadas a los archivos/specs de este Change, incluyendo concurrencia real de toma, pérdida/reconexión de notificaciones, caída y finalización tardía del ejecutor, efecto externo ambiguo y proyección de «Trabajo actual». No se harán llamadas facturables para simular concurrencia.
- Contradicciones observadas que el diseño debe resolver explícitamente: el contrato/spec de transacción exige `max_global_jobs = 1`, mientras `src/minime/api/app.py` declara `_RUN_WORKER_LIMIT = 2`; el comentario de startup dice que F1 no hace recuperación autónoma, pero el mismo `lifespan` reclama Runs y crea tareas de ejecución; y el Issue pide separación planificador/ejecutor mientras `_execute_request_in_fresh_session` invoca `execute_project_request`, que recorre el flujo completo. Estas son brechas del código respecto de la autoridad, no decisiones silenciosas del Change.
