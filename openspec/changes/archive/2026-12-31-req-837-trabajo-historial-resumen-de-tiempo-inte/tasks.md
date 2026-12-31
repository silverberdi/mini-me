# Tasks

## 1. Read model and source boundaries

- [x] 1.1 Censar en el código los repositorios/servicios existentes de Runs, eventos, intervalos, intervenciones, ledger y la fuente opcional de #836; registrar en el Change los consumidores reutilizados y confirmar que la consulta queda limitada a `project_id` + `run_id`, sin nuevas tablas ni escritores. Verificar con búsquedas estáticas acotadas a los archivos identificados y revisión del diff.
- [x] 1.2 Implementar la proyección de solo lectura del detalle terminal con validación de terminalidad/pertenencia, calidad por sección y estados `sin dato`/`parcial`; componer resumen temporal y etapas desde las autoridades existentes. Verificar con `pytest tests/test_terminal_run_history_detail.py -k "scope or telemetry or stage"`.
- [x] 1.3 Implementar la normalización de intervención y el adaptador opcional de rescate #836, preservando procedencia e idempotencia visual y sin inferir ausencias. Verificar con `pytest tests/test_terminal_run_history_detail.py -k "intervention or rescue"`.

## 2. Confirmed usage and honest time visualization

- [x] 2.1 Añadir al read model el desglose de tokens y liquidaciones por proveedor/modelo efectivos, deduplicado por identidad de uso y fail-closed ante importe, atribución o liquidación no verificables. Verificar con `pytest tests/test_terminal_run_history_detail.py -k "cost or token or duplicate"`.
- [x] 2.2 Implementar la decisión de barra única trabajo/espera/no clasificado basada en intervalos fiables y conciliables, omitiéndola ante huecos o contradicciones. Verificar con `pytest tests/test_terminal_run_history_detail.py -k "bar or interval"`.
- [x] 2.3 Cubrir en el mismo fixture local/privado los Runs completado, fallido y cancelado, dos modelos con reintento facturado, espera humana, recuperación Watchdog, rescate externo confirmado y telemetría parcial. Verificar con `pytest tests/test_terminal_run_history_detail.py`.

## 3. Trabajo → Historial UI

- [x] 3.1 Añadir la apertura del detalle terminal desde la fila existente de Historial sin cambiar columnas, filtros, paginación ni navegación de Trabajo actual; renderizar resumen, calidad, etapas, eventos, consumo y evidencia del Run seleccionado. Verificar con `node --test frontend/tests/trabajo-historial-detalle-terminal.test.mjs`.
- [x] 3.2 Añadir estados accesibles `sin dato`/`parcial`, ausencia segura de barra y enlaces de evidencia, manteniendo intactas las superficies de Trabajo actual y Dashboard. Verificar con `node --test frontend/tests/trabajo-historial-detalle-terminal.test.mjs -t "partial|scope|existing"`.
- [x] 3.3 Crear un escenario Playwright con fixture local o privado que navegue desde `/trabajo`, seleccione un Run terminal, observe la lectura acotada y compruebe DOM para resumen, tabla, intervención, coste deduplicado y omisión de barra cuando corresponda. Verificar con `npm --prefix frontend run test:e2e -- e2e/trabajo-historial-detalle-terminal.spec.ts`.

## 4. Integración y regresión acotada

- [x] 4.1 Ejecutar el contrato backend y la presentación frontend del Change junto con el E2E del detalle, conservando evidencia de invocación, resultado, identidad del fixture y ausencia de llamadas a proveedores/escrituras. Verificar con `pytest tests/test_terminal_run_history_detail.py` y `npm --prefix frontend run test:e2e -- e2e/trabajo-historial-detalle-terminal.spec.ts`.
- [x] 4.2 Revisar el diff final del Change para confirmar que solo contiene la proyección/detalle, sus pruebas y los artefactos solicitados; verificar que no se añadieron migraciones, columnas de Historial, métricas en vivo, rutas de scheduler, cambios en #830/#831 ni código de #836.

Apply note: the candidate Angular bundle was built from this worktree and the exact detail Playwright spec passed against `MINIME_STATIC_DIR=frontend/dist/minime-frontend/browser`; the screenshot was written under the OS temp directory using `process.pid`. The backend contract passed in an isolated `/tmp/req837-venv` containing the declared project dependencies. The E2E now seeds and cleans a private PostgreSQL `_test` fixture, invokes the real `/api/v1/projects/.../history-detail` endpoint (HTTP 200), and uses no `route.fulfill` mocks for application data. The usage projection fails closed when no explicit Run-linked job identity exists and a scoped regression test prevents `change_name` fallback. No published-version evidence is used.
