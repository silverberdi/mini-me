# Proposal

## Why

La proyección de autonomía ya distingue recuperación de Watchdog, gobernanza y evidencia incompleta, pero no ofrece una entrada durable y autenticada para conservar una intervención técnica externa que destraba un Run. Como consecuencia, una intervención realizada por un operador o agente fuera de Watchdog no puede atribuirse de forma verificable al mismo Run y etapa sin inferencias retrospectivas, y la gráfica no puede mostrar con honestidad su cobertura.

Este cambio establece esa trazabilidad para el Issue #836, que está pausado y no autoriza activaciones, despliegues ni cambios en corridas de producción.

## What Changes

- Añadir al registro durable existente de eventos/acciones por Run una entrada idempotente para intervenciones externas autenticadas y autorizadas, vinculada a proyecto, Run, etapa, intento cuando exista, actor, agente declarado opcional, motivo, acción, hora y referencia sanitizada a evidencia.
- Validar pertenencia del Run al proyecto y correspondencia de la etapa; mantener la escritura como auditoría append-only que no cambia estado ni ejecuta el rescate.
- Reutilizar una única guía/skill operativa para que Codex, Antigravity u otro asistente autorizado registre la intervención; la identidad declarada no determinará por sí sola el origen y una intervención de Antigravity actuando como Watchdog seguirá siendo Watchdog.
- Clasificar una entrada como rescate externo confirmado únicamente cuando la acción y la evidencia estén vinculadas al mismo Run y etapa; conservar como intento/no confirmado los casos ambiguos, fallidos, sin evidencia o destrabados por otro mecanismo.
- Hacer que la proyección temporal de autonomía distinga rescate externo, recuperación de Watchdog, gobernanza e intento no confirmado, muestre desglose por actor cuando exista evidencia, excluya solo la etapa rescatada del numerador autónomo y revele cobertura incompleta sin rellenar historial.
- Garantizar idempotencia, aislamiento entre proyectos, no atribución por proximidad temporal y protección de secretos, prompts, tokens y logs crudos.
- No crear una cola, parser de comandos, diseño nuevo de Dashboard, mecanismo de rescate paralelo ni inferencia de autonomía por ausencia de registros.

## Capabilities

### New Capabilities

- `external-run-intervention-telemetry`: registro autenticado, validación, idempotencia y clasificación de rescates externos por Run y etapa usando el ledger durable existente.

### Modified Capabilities

- `temporal-multiseries-telemetry`: la proyección de autonomía incorpora rescates externos confirmados, intentos no confirmados y cobertura no observable, manteniendo separadas las recuperaciones de Watchdog y la gobernanza.
- `run-stall-watchdog`: la clasificación y evidencia de recuperación de Watchdog debe permanecer separada de las intervenciones externas, sin atribuir por identidad del agente ni por proximidad temporal.

## Impact

- Afecta los modelos/repositorios/servicios existentes del ledger de eventos o acciones por Run, la API autenticada para registrar acciones y el servicio de proyección temporal de autonomía.
- Requiere una migración PostgreSQL/Alembic conservadora solo si el registro durable actual no contiene los campos necesarios; no añade una tabla paralela si el ledger existente puede extenderse.
- Requiere una guía/skill operativa reutilizada por los agentes autorizados y pruebas enfocadas de API, persistencia, clasificación, aislamiento entre proyectos e integración con la proyección existente.
- No cambia estados de Run, despacha agentes, ejecuta rescates, inicia scheduler, usa modelos pagos, modifica producción ni rediseña la UI.
