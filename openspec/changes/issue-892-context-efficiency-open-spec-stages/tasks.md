# Tasks

## 1. Inventario y contrato de contexto

- [ ] 1.1 Mapear en `orchestration_coordinator.py` las rutas Explore, Propose/Update/Continue, Apply, Verify y Sync/Archive, y verificar con una prueba/artefacto de inventario qué fuentes se envían, cuáles quedan locales y cuáles se consultan bajo demanda.
- [ ] 1.2 Definir el contrato de categorías mínimas por etapa y el formato sanitizado del manifest, verificando que los requisitos de `stage-context-efficiency` cubren Codex nativo, Antigravity nativo y OpenCode sin cambiar roles, proveedores ni workflows.
- [ ] 1.3 Auditar `agent_runner.py`, `implementer_runner.py`, `reviewer_runner.py`, `opencode_adapter.py` y `capability_manifest.py`, verificando que la matriz de transporte documenta instrucciones, reglas/skills, ticket, artefactos, diff, historial, herramientas, pruebas y acceso bajo demanda sin secretos ni prompts íntegros.

## 2. Evidencia de uso y recuperación

- [ ] 2.1 Integrar el manifest con la telemetría/ledger existente de invocaciones y reservas, verificando con pruebas focalizadas que separa bytes/hash/categorías, input/output/cache/costo observados, límites reservados y unidades de cuota desconocidas.
- [ ] 2.2 Verificar en `orchestration_coordinator.py` la correlación por run, etapa, ronda, intento, fingerprint, claim/fence y candidato, y cubrir con pruebas una recuperación correcta, un resultado parcial, una respuesta ambigua y una nueva ejecución legítima sin redespacho duplicado.
- [ ] 2.3 Añadir contraejemplos de contexto insuficiente y dependencia nueva, verificando que la expansión bajo demanda o el fallback fail-closed preservan restricciones, decisiones humanas, seguridad, independencia y cobertura de Verify.

## 3. Comparación transversal y pruebas

- [ ] 3.1 Construir fixtures sanitizados por etapa y familia de ejecutor, verificando antes/después el paquete enviado, repeticiones, llamadas, duración y uso observado sin convertir reservas o cuotas en tokens facturados.
- [ ] 3.2 Ejecutar únicamente `pytest tests/test_stage_context_efficiency.py`, `node --test frontend/tests/stage-context-efficiency.test.mjs` y `npm --prefix frontend run test:e2e -- e2e/stage-context-efficiency.spec.ts`, verificando casos normales, contraejemplos, recuperación e independencia.
- [ ] 3.3 Ejecutar la validación real de PostgreSQL aislado y, cuando corresponda, el comando específico de staging E2E para el flujo commit/telemetría, verificando ausencia de llamadas pagadas, modificación de producción, cambios de perfiles, pools o timeouts.

## 4. Cierre de evidencia

- [ ] 4.1 Validar el Change con `openspec validate issue-892-context-efficiency-open-spec-stages --strict --json` y verificar que todos los manifests, comandos, resultados y SHA del candidato están correlacionados y sanitizados.
- [ ] 4.2 Presentar una matriz final por etapa/ejecutor con redundancias demostradas, límites de evidencia y controles de calidad, verificando que no se declaran ahorros, costos o calidad sin observación reproducible.
