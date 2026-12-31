# Design

## Context

El proposal define el detalle terminal de Historial. La tabla actual vive en `frontend/src/app/features/trabajo/trabajo.component.ts` y consume la proyección existente de `/api/v1/orchestration/runs`; los contratos de eventos, etapas, coste liquidado, Watchdog y telemetría temporal ya existen en `execution-operations-dashboard`, `pwa-runs-and-pipeline-observability`, `temporal-multiseries-telemetry`, `run-stall-watchdog` y `durable-cost-settlement`. El nuevo dato debe ser una lectura acotada por proyecto y Run, sin mutar PostgreSQL ni cambiar los consumidores actuales.

## Goals / Non-Goals

**Goals:**

- Componer un DTO/read model específico del detalle terminal con identidad, calidad de evidencia, resumen, etapas, intervenciones, uso y coste.
- Reutilizar repositorios/servicios de Runs, eventos, intervalos, intervenciones y `budget_ledger`, aplicando filtros por `project_id` y `run_id` en la fuente.
- Mantener una sola autoridad de coste y una sola clasificación de rescate; hacer deduplicación por `usage_identity` y enlazar rescates #836 solo si la fuente existe.
- Presentar estados `sin dato`/`parcial` y la barra únicamente después de validar cobertura y conciliación.
- Verificar el recorrido con fixture local o privado y navegador real, ligado a los archivos del Change.

**Non-Goals:**

- No cambiar el esquema PostgreSQL, crear una tabla de resumen, reescribir telemetría histórica ni implementar #836.
- No añadir columnas al grid de Historial, tendencias, autonomía por Run, métricas en vivo, llamadas a proveedores, escrituras, scheduler, producción, Trabajo actual, Dashboard global, #830 o #831.
- No inventar intervalos, precios, ausencia de intervención, atribución de modelo ni evidencia de etapas no ejecutadas.

## Decisions

### 1. Read model dedicado sobre autoridades existentes

Se añadirá una lectura de detalle terminal que reciba explícitamente proyecto y Run y componga sus secciones desde las fuentes durables existentes. Se elige esta composición frente a persistir un snapshot porque evita una segunda autoridad, conserva correcciones/retención de las fuentes y cumple que Historial sea de solo lectura.

La respuesta tendrá identidad de proyecto/Run, estado terminal, `data_quality` por sección, resumen temporal, etapas, eventos/intervenciones, usage breakdown, settlements y la decisión de barra. El backend validará terminalidad y pertenencia antes de unir datos; nunca devolverá el primer Run coincidente ni agregará datos globales.

### 2. Conciliación explícita de intervalos

El servicio reutilizará intervalos observados de etapas/invocaciones y eventos de espera existentes. Calculará trabajo y espera solo cuando haya límites suficientes, cobertura no contradictoria y una conciliación verificable con la duración total. El residuo conocido se conserva como `unclassified`; los huecos desconocidos hacen que la barra se omita. La UI no recalculará ni rellenará porcentajes.

Se consideró reutilizar directamente la proyección temporal del Dashboard. Se descarta porque su ventana y agregación son globales/proyecto; el detalle necesita una unidad terminal individual y evidencia navegable.

### 3. Intervención y rescate con procedencia

Los eventos existentes se normalizarán en categorías de presentación (espera humana, aprobación normal, diagnóstico, recuperación Watchdog y rescate externo confirmado) conservando `source`, timestamp, stage y enlace/evidence reference. El adaptador #836 será opcional y de solo lectura: si no puede enlazar una identidad exacta, devuelve cobertura incompleta en vez de inferir. Los intentos no confirmados y los registros históricos incompletos no se promueven a rescate.

### 4. Coste desde el ledger confirmado

La proyección filtrará liquidaciones por Run mediante su identidad de uso, agrupará por provider/model efectivo y deduplicará por `usage_identity`. Tokens sin settlement permanecen visibles como uso parcial/sin coste; saldo, precio de catálogo y perfil configurado no son entradas del cálculo. Esta decisión conserva la autoridad de `durable-cost-settlement` y evita duplicar cargos de reintentos.

### 5. Detalle visual contenido dentro de Historial

La navegación existente de una fila abrirá el detalle terminal asociado al mismo contexto de Trabajo → Historial. Se reutilizarán componentes y estilos de Trabajo cuando sea posible; no se modifica la forma de ordenar, paginar o filtrar el grid. El componente mostrará una sola barra opcional y una tabla de etapas con enlaces de evidencia, con estados accesibles para `sin dato` y `parcial`.

### 6. Evidence and removal ledger

La verificación combinará pruebas de contrato/proyección y un spec Playwright con fixture local o privado que observe la respuesta real de lectura y el DOM; los mocks no se presentarán como E2E. El backend debe demostrar que no invoca proveedores ni escribe durante la consulta.

Removal Ledger: `NONE` para comportamiento reemplazado. Este Change añade una proyección de detalle sin sustituir la tabla, los eventos, el ledger, el servicio Watchdog ni la telemetría existentes; el Apply deberá confirmar estáticamente que no se dejan rutas duplicadas ni escritores nuevos.

## Apply source census

The implementation reuses the following existing read authorities and consumers: `src/minime/domain/models.py` (`OrchestrationRun`, `OrchestrationStageEvent`, `BudgetLedgerEntry`), `src/minime/domain/interfaces.py` (Run, stage-event, ledger and operator-action repository contracts), `src/minime/db/repository.py` (the PostgreSQL repositories), `src/minime/services/temporal_multiseries_telemetry_service.py` and `src/minime/services/settled_cost_projection.py` (existing interval and settlement semantics), and `frontend/src/app/features/trabajo/trabajo.component.ts` (the existing Historial grid). The new `TerminalRunHistoryDetailService` is read-only and is invoked with both `project_id` and `run_id`; it creates no tables, migrations, ledger entries, events, provider calls, or scheduler routes. The optional #836 rescue shape is consumed only when a confirmed source is present in existing run evidence.

## Risks / Trade-offs

- **[Riesgo]** Los eventos históricos pueden carecer de límites o atribución suficientes → marcar la sección `parcial`/`sin dato` y omitir la barra, nunca estimar.
- **[Riesgo]** El contrato #836 puede variar o no estar desplegado → usar un adaptador opcional de lectura y exponer cobertura limitada sin bloquear el resto del detalle.
- **[Riesgo]** Un Run con muchos eventos puede producir una respuesta pesada → limitar el detalle al Run seleccionado, ordenar cronológicamente y reutilizar las consultas existentes; no introducir cache operativa nueva.
- **[Riesgo]** Una liquidación repetida puede duplicar el total → deduplicar por la identidad durable y cubrir el caso con fixture de reintento.

## Migration Plan

No hay migración de datos ni despliegue autorizado en este Change. Apply implementará la lectura y la UI sobre el esquema vigente; Verify ejecutará checks acotados con fixture local/privado. Rollback consiste en retirar la ruta/componente nuevo del candidato, dejando intactas las fuentes existentes.

## Open Questions

Ninguna decisión material queda abierta. La forma exacta del enlace de evidencia debe adaptarse al contrato real encontrado en Apply sin cambiar el comportamiento especificado.
