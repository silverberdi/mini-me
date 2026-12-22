# Proposal

## Why

El planificador actual acepta trabajo asíncrono, pero el coordinador sigue ejecutando la secuencia completa dentro de una llamada de fondo; el trabajo pendiente de una etapa no queda representado como una unidad durable que otro proceso pueda recuperar sin depender de una notificación o de la vida del proceso anterior. El Issue #753 necesita separar la decisión/entrega de una etapa de su ejecución, permitiendo que proyectos independientes progresen en paralelo mientras cada proyecto conserva su propio orden FIFO y haciendo observable la recuperación sin duplicar efectos externos.

## What Changes

- Introducir despacho durable por `project/run/etapa/intento`, con una toma atómica, propietario vigente, fencing y resultado monotónico antes y después de entregar la etapa al ejecutor.
- Persistir la espera de despacho, ejecución, recuperación, reconciliación y ambigüedad en los registros PostgreSQL existentes de Run, stage events, claims e intentos; incluir inicio, fin, espera observable, intento, identidad efectiva de recurso/modelo cuando exista, resultado y referencia de liquidación únicamente cuando haya evidencia.
- Separar el bucle del planificador de la espera por una llamada lenta del agente: el planificador entrega como máximo una etapa efectiva por proyecto en cada decisión, conserva FIFO por proyecto y permite ejecución paralela entre proyectos independientes.
- Recuperar pendientes al iniciar y en ciclos periódicos, usando `LISTEN/NOTIFY` solo como aviso; una reconexión o notificación perdida deberá converger leyendo PostgreSQL.
- Reconciliar PR, publicación, consumo u otros efectos externos observables antes de reintentar; si el proveedor no permite saber si aceptó la llamada, conservar el intento como ambiguo y no redispararlo automáticamente.
- Exponer en la API y en «Trabajo actual» el estado durable de la etapa (espera de despacho, activa, recuperación o reconciliada), su razón observable y la intervención requerida cuando realmente exista; reutilizar la proyección de Run y la reconexión SSE de #731.
- Mantener fuera de alcance la cola de tickets, el rediseño multiproyecto de UI, un runner nuevo, una cola FIFO global, las políticas de costo productivas, el despliegue y cualquier promesa de entrega exactamente una vez de efectos externos. Un límite global solo podrá bloquear proyectos cuando represente un recurso compartido explícitamente configurado y observable; no será la autoridad del orden FIFO.

## Capabilities

### New Capabilities

- `durable-sequential-dispatch`: despacho por etapa durable y recuperable que conserva exclusión secuencial, fencing, reconciliación de efectos externos y estados observables de Run.

### Modified Capabilities

- `transaction-and-concurrency-contract`: ajustar la admisión para distinguir el límite de un proyecto del uso opcional de recursos globales; la autoridad FIFO y el límite de ejecución ordinario son por proyecto.

Este Change contiene el delta explícito de esa capacidad: la admisión ordinaria no usará `max_global_jobs = 1` como cola transversal. Cada proyecto tendrá como máximo un Run efectivo por defecto; un límite global solo podrá activarse para un recurso compartido identificado, configurado y observable. Si existe un modo secuencial de respaldo durante una migración, será explícito, no cancelará Runs activos y tendrá una condición durable de salida.

## Impact

- Código afectado: coordinador nativo, servicio de scheduler/wake-up y recuperación, repositorios PostgreSQL de Runs/claims/intentos/eventos, proyección/API de supervisión y cliente PWA/SSE.
- Persistencia: reutilizar las tablas y contratos existentes cuando cubran la identidad; cualquier migración debe ser mínima, reversible y conservar datos históricos. No crear una cola duplicada de tickets. La identidad de coordinación debe incluir `project_id` para que una espera de A no reordene ni bloquee la cola de B.
- Verificación: pruebas PostgreSQL acotadas a los archivos/specs de este Change, incluyendo concurrencia real de toma, pérdida/reconexión de notificaciones, caída y finalización tardía del ejecutor, efecto externo ambiguo y proyección de «Trabajo actual». No se harán llamadas facturables para simular concurrencia.
- Contradicciones observadas que el diseño debe resolver explícitamente: la spec transversal exige `max_global_jobs = 1`, pero la intención acordada para este Change exige paralelismo entre proyectos; la solución debe separar FIFO/concurrencia por proyecto de cualquier límite global de recurso compartido. También deben resolverse la discrepancia entre el comentario de startup y la recuperación efectiva, y la frontera planificador/ejecutor mientras `_execute_request_in_fresh_session` invoca `execute_project_request`. Estas son brechas del código respecto de la autoridad, no decisiones silenciosas del Change.
- Relación con #754: #753 cubre la admisión durable, el aislamiento FIFO por proyecto y la recuperación de entregas; #754 conserva el ciclo completo en paralelo, la política/configuración operativa de capacidades globales y la proyección multiproyecto del dashboard. Ningún Change podrá introducir una segunda autoridad de admisión. Mientras #754 no esté aplicado, la capacidad global compartida permanecerá en modo explícito `NOT_CONFIGURED`/`WAIT`, sin reinterpretarse como serialización FIFO de todos los proyectos.
