# Proposal

## Why

El Dashboard sigue reduciendo la actividad a un único Run global, por lo que oculta el trabajo concurrente de otros proyectos y mezcla identidad de proyecto con estado operativo. #797 necesita una vista de lectura que muestre cada proyecto activo y su propio Run autoritativo sin introducir otra fuente de estado.

## What Changes

- Sustituir el resumen global de un solo Run y el bloque separado de progreso por un grid de tarjetas, una por proyecto activo según `GET /api/v1/projects`.
- Resolver cada Run exclusivamente desde el `active_run` del proyecto y la colección de Runs ya cargada; no usar fechas ni el primer Run global.
- Mostrar nombre, progreso general solo cuando existe evidencia, progreso del issue con su etapa real, estados de espera y el indicador no interactivo de atención humana real.
- Aplicar una, dos o tres columnas según el ancho de pantalla, manteniendo las demás secciones del Dashboard y las rutas existentes sin cambios.
- Agrupar la vista en dos pestañas accesibles: “Trabajo activo” como pestaña predeterminada y “Telemetría y cuota” para las gráficas, métricas, filtros y cuota existentes.
- Compactar las tarjetas sin limitar su cantidad; mostrar el porcentaje y la barra solo cuando exista evidencia, separar visualmente cambio/etapa e issue/estado, y enlazar únicamente la atención humana al Run y proyecto exactos.
- Añadir pruebas unitarias enfocadas y Playwright privado para cuatro proyectos, estados vacíos, gates humanos, esperas técnicas, reconexión y separación por proyecto.
- Ampliar la prueba privada a 3, 6 y 8 proyectos activos, dos gates humanos simultáneos y la navegación/visibilidad de ambas pestañas en los tres anchos.

## Capabilities

### New Capabilities

### Modified Capabilities

- `execution-operations-dashboard`: el resumen activo del Dashboard pasa de un Run seleccionado a tarjetas independientes por proyecto activo.

## Impact

El cambio afecta únicamente a `DashboardComponent`, sus modelos de lectura ya existentes y pruebas frontend. No cambia API, persistencia, scheduler, rutas de Trabajo, Trabajo actual o Backlog, ni añade controles o acciones.
