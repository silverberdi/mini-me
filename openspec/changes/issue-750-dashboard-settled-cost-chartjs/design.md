# Design

## Context

`TemporalMultiseriesTelemetryService._point()` (`src/minime/services/temporal_multiseries_telemetry_service.py`) actualmente promedia los valores por bucket (`sum(...) / len(values)`), lo cual es incorrecto para la dimensión `cost`. `OperationsDashboardService.get_overview()` (`src/minime/services/dashboard_service.py`) ya sirve `/api/v1/dashboard/overview` a `DashboardComponent` (`frontend/src/app/features/dashboard/dashboard.component.ts`). En el frontend (`frontend/package.json`), Angular está en `^18.2.0` sin `chart.js` instalado.

## Goals / Non-Goals

**Goals:**
- Reemplazar únicamente la gráfica de Costos del Dashboard por una proyección reconciliable de cargos liquidados únicos de `budget_ledger` y un componente mínimo reutilizable de Chart.js 4 directo en Angular 18.2.
- Preservar precisión decimal (`Decimal`) hasta la capa de presentación, evitando promedios o duplicación de cargos de reintento.
- Mantener una única instancia de Chart.js por montaje, actualizando datos in-place sin reconstruir el canvas ni perder la selección al refrescar.
- Soportar interacción por puntero, toque y teclado más alternativa textual accesible.

**Non-Goals:**
- Migrar Tiempos (#752), Calidad (#751) u otras vistas.
- Actualizar Angular o añadir wrappers de terceros (`ng2-charts`, etc.).
- Modificar liquidación, reservas de presupuesto, relojes, ejecución, providers, perfiles ni cola.
- Introducir condicionales por nombre de proveedor, modelo, ejecutor o proyecto.

## Decisions

1. **Proyección de lectura única y reconciliable sobre `budget_ledger`:**
   - Leer una sola vez los registros únicos de `budget_ledger` dentro del rango/proyecto filtrado (`id` / `usage_identity` único), incluyendo runs fallidos o cancelados.
   - Mantener `Decimal` en las sumas de backend y serializar importes exactos sin promediar ni sumar promedios.
   - Exponer:
     - **Resumen por período** (barras apiladas) con el total del rango y modo de desglose seleccionable: `by_project` **o** `by_model` (`provider / canonical_model_identity` efectivo), mutuamente excluyentes como sumandos.
     - **Detalle por proyecto/run/etapa/reintento** con vínculo verificable (`job_id`, `reservation_id`, `stage`, modelo efectivo), agrupando cargos sin atribución verificable bajo la etiqueta explícita `Sin atribuir` sin confundirlos con cero (`0`) ni con dato faltante (`null`).
   - Conservar los filtros de período (`window_days`) y proyecto (`project_id`) entre resumen y detalle.

2. **Componente mínimo compartido de Chart.js 4 (`frontend/src/app/shared/settled-cost-chart/` o `chartjs-panel/`):**
   - Instalar `chart.js` (`^4.x`) directamente en `frontend/package.json` registrando únicamente los controladores/elementos/escalas necesarios (tree-shakeable: `BarController`, `BarElement`, `CategoryScale`, `LinearScale`, `Tooltip`, `Legend`).
   - Crear una instancia de `Chart` en `ngAfterViewInit` (o `afterNextRender`) y destruirla en `ngOnDestroy`.
   - Ante nuevos `@Input()` / signals de datos, mutar `chart.data` y llamar `chart.update('none')` sin destruir ni recrear la instancia, preservando el punto/barra seleccionado si sigue presente en el nuevo conjunto de datos.
   - Exponer selección por clic/toque y navegación por teclado + tabla/resumen textual accesible para lectores de pantalla.

3. **Aislamiento de Tiempos y Calidad en `DashboardComponent`:**
   - Cuando `selectedDimension() === 'cost'`, renderizar el nuevo componente Chart.js de costo liquidado + su detalle reconciliable.
   - Cuando `selectedDimension()` sea `'autonomy'` o `'time'`, mantener intacta la presentación actual sin cambios hasta #751 y #752.

## Risks / Trade-offs

- [Bundle size en Angular 18.2 al añadir `chart.js`] → registrar solo módulos de barras/escalas/tooltip/leyenda en lugar de `chart.js/auto`.
- [SSR/tests Node sin DOM Canvas] → encapsular el acceso a `HTMLCanvasElement.getContext('2d')` de forma segura cuando no haya contexto gráfico en pruebas unitarias Node.
- [Cargos huérfanos o sin etapa/modelo] → agrupar explícitamente en `Sin atribuir` y validar en pruebas que la suma de resumen, desglose y detalle sea idéntica.
