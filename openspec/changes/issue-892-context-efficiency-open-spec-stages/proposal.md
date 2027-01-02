# Proposal

## Why

Las etapas OpenSpec pueden transportar instrucciones, reglas, artefactos, historial y resultados repetidos sin una medición común que distinga el contexto realmente enviado del que el agente puede consultar bajo demanda. Esto aumenta latencia, tokens y presión de cuota de forma difícil de atribuir, mientras que #880 ya aporta identidad durable, recuperación y telemetría que deben reutilizarse sin copiar el paquete de revisión a otras etapas.

## What Changes

- Auditar el recorrido real de Explore, Propose/Update/Continue, Apply, Verify y Sync/Archive, incluyendo los transportes Codex nativo, Antigravity nativo y OpenCode con proveedores autorizados.
- Definir un contrato agnóstico de etapa para el paquete mínimo suficiente: ticket, restricciones, artefactos, candidato/base, pruebas, decisiones y acceso adicional bajo demanda según el objetivo de cada etapa.
- Separar y medir contexto enviado, contexto local accesible y contexto recuperado bajo demanda, con manifiestos sanitizados de fuentes, bytes, hashes, repeticiones, duración y uso observado; distinguir reservas conservadoras de consumo real y de unidades de cuota del proveedor.
- Capturar el payload en las fronteras reales Mini me→CLI/harness y, cuando sea observable, OpenCode→proveedor; aplicar una optimización en cada builder/dispatch solo cuando una redundancia concreta quede demostrada y documentar sin cambios las rutas que ya sean mínimas.
- Reutilizar identidad, claims/fencing, reconciliación, checkpoints y ledger de #880 para recuperaciones y rondas correctivas, sin redespachar solicitudes aceptadas o ambiguas ni crear un ledger paralelo.
- Validar eficiencia contra una línea base reproducible y contraejemplos de contexto insuficiente, preservando seguridad, trazabilidad, independencia, cobertura y calidad; no cambiar modelos, proveedores, roles, presupuestos ni workflows nativos.

## Capabilities

### New Capabilities

- `stage-context-efficiency`: contrato observable para construir, transportar, medir y recuperar contexto suficiente y eficiente por etapa OpenSpec y familia de ejecutor.

### Modified Capabilities

- Ninguna. Los contratos existentes de OpenSpec, Apply/Verify, revisión independiente, identidad y recuperación se reutilizan; los cambios de comportamiento de contexto se concentran en la nueva capacidad.

## Impact

- Orquestación: construcción de prompts/paquetes en `orchestration_coordinator.py` para Explore, Propose/Update/Continue, Apply, Verify y Sync/Archive.
- Transporte y ejecución: `agent_runner.py`, `implementer_runner.py`, `reviewer_runner.py`, `opencode_adapter.py` y `capability_manifest.py`.
- Evidencia: `opencode_budget_gateway.py`, telemetría de invocaciones y persistencia existente de intentos, claims, resultados y reservas.
- Pruebas focalizadas de dispatch, transporte, persistencia y recuperación de cada etapa y de las tres familias de ejecutor; no se exige UI nueva ni E2E de pantalla si no se modifica UI, y no se realizan llamadas pagadas nuevas ni cambios productivos.
