# Proposal

## Why

Actualmente el Dashboard de mini me muestra las tres dimensiones temporales independientes (`Calidad / Autonomía`, `Tiempos de Entrega` y `Costo liquidado`), pero no permite al operador comparar directamente qué configuración efectiva (ejecutor, proveedor y modelo) conviene para trabajos comparables en términos de duración total observada, costo liquidado en USD y resultado real de la etapa de Verificación (`Verify`). Esto impide evaluar el balance costo-tiempo-calidad sin confundir reintentos técnicos, falta de liquidación o ejecuciones heterogéneas.

## What Changes

- Agregar una nueva proyección de solo lectura en backend (y endpoint autenticado `/api/v1/dashboard/configuration-comparison`) que une cada `OrchestrationRun` por su `run_id` con:
  - **Duración total observada (eje X)** desde evidencia temporal persistida verificable (`RUN_COMPLETED` o marca terminal verificada posterior a `created_at`).
  - **Costo liquidado en USD (eje Y)** desde cargos únicos en `budget_ledger` (`SETTLEMENT` / `BREACH_SETTLEMENT` con `reservation_id` o `usage_identity`, deduplicados, conservando `USD 0` solo cuando existe liquidación verificada en cero e incluyendo reintentos y fallidos con cargo).
  - **Resultado de Verificación (color y forma)** derivado estrictamente de eventos de etapa `VERIFY` persistidos (`approved_first_pass`, `approved_after_rework`, `rejected`, `no_verdict`), sin usar número de intentos técnicos como retrabajo ni inferir calidad por merge, estado de PR o autonomía.
  - **Configuración efectiva** distinguida por ejecutor, proveedor y modelo, agrupando aparte como `Configuración mixta` cuando en la misma ejecución intervinieron múltiples modelos sin atribución única.
  - **Cohorte de trabajo explícita** (escenario de benchmark o clasificación explícita y verificable de trabajo equivalente cuando exista en evidencia persistida, sin fabricar datos históricos), habilitando resumen comparativo con `n` y cobertura solo dentro de una cohorte común seleccionada y bloqueando todo ranking cuando no exista cohorte común.
  - **Resumen de ejecuciones no graficadas** para runs sin costo liquidado o sin duración total confiable, evitando ubicarlos en el origen `(0, 0)`.
- Agregar en Angular 18.2 una vista de dispersión independiente de las tres gráficas existentes reutilizando Chart.js 4 directo (`ScatterController`), con filtros por período, proyecto, configuración efectiva y cohorte, resumen de no graficados, detalle de run seleccionado y tabla accesible con enlace a la evidencia.

## Capabilities

### New Capabilities

<!-- Ninguna: el comportamiento pertenece al contrato existente del Dashboard de operaciones. -->

### Modified Capabilities

- `execution-operations-dashboard`: Agrega el requisito de vista de dispersión para comparar configuraciones por costo liquidado, duración total observada y resultado de Verificación, independiente de las tres gráficas existentes (`Calidad / Autonomía`, `Tiempos de Entrega` y `Costo liquidado`).

## Impact

- **Backend**:
  - Nuevo servicio de proyección de solo lectura (ej. `src/minime/services/configuration_comparison_service.py`) y método en `OperationsDashboardService` (`src/minime/services/dashboard_service.py`) reutilizando `RequestScopedReadUow`.
  - Nuevo endpoint GET `/api/v1/dashboard/configuration-comparison` en `src/minime/api/app.py`.
- **Frontend**:
  - Nuevo componente Chart.js 4 directo `ScatterChartComponent` (`frontend/src/app/shared/scatter-chart/scatter-chart.component.ts`).
  - Nueva sección independiente en `DashboardComponent` (`frontend/src/app/features/dashboard/dashboard.component.ts`), nuevos tipos y método de consulta en `frontend/src/app/core/models.ts` y `frontend/src/app/core/api.service.ts` / `refresh.service.ts`.
- **Sin cambios destructivos**: No modifica Angular, no agrega wrappers de Chart.js, no altera colas, gates, perfiles, cobros, presupuestos ni redefine las tres gráficas existentes.
