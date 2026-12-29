# Proposal

## Why

El Dashboard sigue reduciendo la actividad a un único Run global, por lo que oculta el trabajo concurrente de otros proyectos y mezcla identidad de proyecto con estado operativo. #797 necesita una vista de lectura que muestre cada proyecto activo y su propio Run autoritativo sin introducir otra fuente de estado.

## What Changes

- Sustituir el resumen global de un solo Run y el bloque separado de progreso por un grid de tarjetas, una por proyecto activo según `GET /api/v1/projects`.
- Resolver cada Run exclusivamente desde el `active_run` del proyecto y la colección de Runs ya cargada; no usar fechas ni el primer Run global.
- Mostrar nombre, progreso general solo cuando existe evidencia, progreso del issue con su etapa real, estados de espera y el indicador no interactivo de atención humana real.
- Aplicar una, dos o tres columnas según el ancho de pantalla, manteniendo las demás secciones del Dashboard y las rutas existentes sin cambios.
- Añadir pruebas unitarias enfocadas y Playwright privado para cuatro proyectos, estados vacíos, gates humanos, esperas técnicas, reconexión y separación por proyecto.

## Capabilities

### New Capabilities

### Modified Capabilities

- `execution-operations-dashboard`: el resumen activo del Dashboard pasa de un Run seleccionado a tarjetas independientes por proyecto activo.

## Impact

El cambio afecta únicamente a `DashboardComponent`, sus modelos de lectura ya existentes y pruebas frontend. No cambia API, persistencia, scheduler, rutas de Trabajo, Trabajo actual o Backlog, ni añade controles o acciones.
