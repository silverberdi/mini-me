# Tasks

## 1. Inventario y contrato de contexto

- [ ] 1.1 Mapear en `orchestration_coordinator.py` `_run_explore`, `_run_propose`, `_run_propose_correction`, `_run_apply_gate_update`, `_run_apply`, `_run_verify`, `_run_code_review`, `_run_proposal_review` y `_run_sync_and_archive` (Sync y Archive por separado), y verificar con un artefacto por primera/ronda correctiva qué fuentes se envían, cuáles quedan locales y cuáles se consultan bajo demanda.
- [ ] 1.2 Definir el contrato de categorías mínimas por etapa y el formato sanitizado del manifest, verificando que los requisitos de `stage-context-efficiency` cubren Codex nativo, Antigravity nativo y OpenCode sin cambiar roles, proveedores ni workflows.
- [ ] 1.3 Auditar `agent_runner.py`, `implementer_runner.py`, `reviewer_runner.py`, `opencode_adapter.py` y `capability_manifest.py`, verificando que la matriz de transporte documenta instrucciones, reglas/skills, ticket, artefactos, diff, historial, herramientas, pruebas y acceso bajo demanda sin secretos ni prompts íntegros.
- [ ] 1.4 Construir una tabla operativa por etapa y primera/ronda correctiva que incluya AGENTS.md, Contrato Rector, `openspec/config.yaml`, reglas por directorio, dependencias, decisiones humanas, checkpoints, claims/fencing, artefactos aprobados, candidato/base y pruebas; verificar lectura/vigencia sin usar límites de bytes, resúmenes no acreditados o una lista heurística de specs como prueba de suficiencia.
- [ ] 1.5 Añadir una prueba de comportamiento que cambie una regla de arquitectura, decisión o dependencia en el worktree y verifique que ninguna etapa reutiliza contexto obsoleto con el mismo Issue; verificar también continuidad de un run previo sin manifest/version ni reescritura retroactiva.

## 2. Evidencia de uso y recuperación

- [ ] 2.1 Integrar el manifest con la telemetría/ledger existente de invocaciones y reservas, verificando con pruebas focalizadas que separa bytes/hash/categorías, input/output/cache/costo observados, límites reservados y unidades de cuota desconocidas.
- [ ] 2.2 Verificar en `orchestration_coordinator.py` la correlación por run, etapa, ronda, intento, fingerprint, claim/fence y candidato, y cubrir con pruebas una recuperación correcta, un resultado parcial, una respuesta ambigua y una nueva ejecución legítima sin redespacho duplicado.
- [ ] 2.3 Añadir contraejemplos de contexto insuficiente y dependencia nueva, verificando que la expansión bajo demanda o el fallback fail-closed preservan restricciones, decisiones humanas, seguridad, independencia y cobertura de Verify.
- [ ] 2.4 Capturar las fronteras reales Mini me→CLI/harness y, cuando exista, OpenCode→proveedor por request/turn e identidad de intento; verificar que Codex/Antigravity solo registran señales nativas observables, el resto queda `UNKNOWN`, los hashes repetidos no se deduplican globalmente y las mediciones no se suman dos veces.

## 3. Comparación transversal y pruebas

- [ ] 3.1 Construir fixtures sanitizados por etapa y familia de ejecutor, verificando antes/después en los builders/dispatch reales el paquete enviado, repeticiones, llamadas, duración y uso observado; si una ruta ya es mínima, registrar esa conclusión sin cambiarla.
- [ ] 3.2 Aplicar una optimización por cada redundancia demostrada en el constructor/dispatch real y verificar con la misma captura end-to-end que no se eliminaron reglas, decisiones humanas, dependencias, claims/fencing, independencia ni capacidad de Verify; no crear UI nueva ni E2E de pantalla para manifiestos.
- [ ] 3.3 Ejecutar únicamente `pytest tests/test_stage_context_efficiency.py`, `pytest tests/test_stage_context_continuity_postgres.py` y `node --test tests/test_stage_context_transport.mjs`, verificando dispatch, transporte, persistencia, recuperación y continuidad; añadir una prueba de navegador solo si el cambio modifica una UI existente.
- [ ] 3.4 Ejecutar la validación real de PostgreSQL aislado para continuidad/claims/reservas y, solo cuando corresponda, el comando específico de staging E2E para el flujo commit/telemetría, verificando ausencia de llamadas pagadas, modificación de producción, cambios de perfiles, pools o timeouts.

## 4. Cierre de evidencia

- [ ] 4.1 Validar el Change con `openspec validate issue-892-context-efficiency-open-spec-stages --strict --json` y verificar que todos los manifests, comandos, resultados y SHA del candidato están correlacionados y sanitizados.
- [ ] 4.2 Presentar una matriz final por etapa/ejecutor con redundancias demostradas, límites de evidencia y controles de calidad, verificando que no se declaran ahorros, costos o calidad sin observación reproducible.
