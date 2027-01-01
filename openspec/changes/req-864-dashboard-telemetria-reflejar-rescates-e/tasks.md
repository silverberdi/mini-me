# Tasks

## 1. Evidencia y proyección temporal

- [x] 1.1 Extender la lectura request-scoped de `TemporalMultiseriesTelemetryService` para cargar los registros #836 por conjunto de Run, filtrar `confirmed`/`external` y exponer conteo, actor y cobertura sin relabelar Watchdog o gobernanza; verificar con `pytest tests/test_temporal_multiseries_telemetry.py tests/test_external_run_intervention_telemetry.py`.
- [x] 1.2 Implementar la extracción de intervalos externos con límites autoritativos, recorte de ventana y exclusión fail-closed de marcas ausentes/contradictorias, sin sumar rescate a trabajo efectivo; verificar con `pytest tests/test_temporal_multiseries_telemetry.py`.
- [x] 1.3 Añadir casos enfocados del Run `3fbbb8af-026b-40ca-a802-c78916e0da95` y de ausencia/no-data a la prueba temporal, comprobando los conteos y la separación de medidas; verificar con `pytest tests/test_temporal_multiseries_telemetry.py -k 'external or rescue or no_data or time'`.

## 2. Cuellos de botella y contrato API

- [x] 2.1 Extender `StageBottleneckService` y sus DTOs para proyectar `external_rescue_wait` como categoría independiente, fusionar solapamientos sin doble conteo y conservar cobertura no medida; verificar con `pytest tests/test_stage_bottleneck_service.py`.
- [x] 2.2 Cubrir el endpoint de cuellos de botella y la serialización temporal con rescate completo, rescate incompleto, espera humana y trabajo activo; verificar con `pytest tests/test_stage_bottleneck_api.py tests/test_temporal_multiseries_telemetry_postgres_e2e.py`.
- [x] 2.3 Retirar o corregir consumidores de categorías antiguas dentro del alcance, conservando compatibilidad de campos existentes y sin introducir migración o fuente de datos paralela; verificar con `pytest tests/test_dashboard_overview_batch_read.py tests/test_stage_bottleneck_api.py`.

## 3. Dashboard y pruebas de navegador

- [x] 3.1 Renderizar las nuevas etiquetas/series de conteo y tiempo de rescate externo, sus estados no-data y la categoría de espera externa en las gráficas existentes, manteniendo filtros y dimensiones actuales; verificar con `node --test frontend/tests/dashboard-autonomy-chart.test.mjs frontend/tests/dashboard-time-chart.test.mjs`.
- [x] 3.2 Actualizar el fixture de Dashboard para representar los tres rescates de referencia, la separación Watchdog/gobernanza y un intervalo incompleto sin inventar duración; verificar con `node --test frontend/tests/dashboard-autonomy-chart.test.mjs frontend/tests/dashboard-time-chart.test.mjs`.
- [x] 3.3 Ejecutar la comprobación E2E real de navegador para temporal telemetry y stage bottlenecks, observando en la respuesta y UI los conteos, categorías y estados de cobertura; verificar con `npm --prefix frontend run test:e2e -- e2e/dashboard-temporal-telemetry.spec.ts e2e/dashboard-stage-bottlenecks.spec.ts`.

## 4. Integración acotada de Verify

- [x] 4.1 Ejecutar la verificación backend enfocada del Change y conservar evidencia de invocación, exit code y efectos para las proyecciones y el endpoint; verificar con `pytest tests/test_temporal_multiseries_telemetry.py tests/test_stage_bottleneck_service.py tests/test_stage_bottleneck_api.py tests/test_external_run_intervention_telemetry.py`.
- [x] 4.2 Ejecutar la verificación frontend enfocada del Change, incluyendo los dos specs de navegador y los tests de componentes relacionados, y confirmar que no se mezclan rescate externo, Watchdog, gate humano ni trabajo efectivo; verificar con `node --test frontend/tests/dashboard-autonomy-chart.test.mjs frontend/tests/dashboard-time-chart.test.mjs` y `npm --prefix frontend run test:e2e -- e2e/dashboard-temporal-telemetry.spec.ts e2e/dashboard-stage-bottlenecks.spec.ts`.
