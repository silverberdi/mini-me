# Proposal

## Why

El encabezado de Proyectos Administrados todavía expone «Rotación automática» y permite `POST /api/v1/system/rotation`, aunque la admisión vigente ya selecciona todos los proyectos autorizados en paralelo, conserva FIFO por proyecto y usa `is_executor` como autorización individual. El control y su semántica global pueden reescribir configuraciones de todos los proyectos y activar pausas involuntarias; el Issue #856 autoriza retirarlos ahora, preservando las pausas legítimas y el historial persistido.

## What Changes

- **BREAKING** Retirar del frontend el checkbox, literal y manejadores `isRotationEnabled()`/`toggleRotation()` de Proyectos Administrados; mantener «+ Nuevo Proyecto», AG Grid, modal y el checkbox individual `Activo`.
- **BREAKING** Retirar `POST /api/v1/system/rotation` y `ProjectService.set_rotation_enabled`, de modo que una llamada a la ruta retirada no pueda modificar autorizaciones, pausas ni configuración.
- Eliminar la dependencia de `rotation_enabled` legado en la autorización individual y retirar consumidores, selector, campos de proyección/modelo y pruebas/contratos obsoletos solo cuando no tengan consumidores legítimos.
- Mantener `execution_policy.is_executor`, la pausa global de seguridad, la pausa efectiva por proyecto, la capacidad compartida, el FIFO remoto y el barrido paralelo real; no reinterpretar ni migrar automáticamente valores históricos de `rotation_enabled`.
- Añadir pruebas focalizadas de UI, API/servicio y admisión que demuestren independencia entre proyectos A/B, ausencia de invocación al endpoint, rechazo de la ruta retirada sin mutación y conservación de pausas legítimas y runs activos.

## Capabilities

### New Capabilities

<!-- No new capability is introduced; this Change removes an obsolete control from existing behavior. -->

### Modified Capabilities

- `openspec/specs/sequential-project-rotation`: retirar el modo global/selector de rotación obsoleto y definir la admisión paralela exclusivamente por autorización individual, sin cambiar FIFO, capacidad ni continuidad de runs.
- `openspec/specs/f5-projects-and-backlog`: conservar la representación y operación de pausas globales y por proyecto, eliminando del encabezado el control global que no debe gobernarlas.

## Impact

- Frontend Angular: `frontend/src/app/features/proyectos/proyectos.component.ts`, modelos y pruebas/E2E focalizadas del encabezado y de `Activo`.
- API y dominio Python: ruta `/api/v1/system/rotation`, `ProjectService`, `ProjectRotationSelector`, modelos/proyecciones y pruebas de admisión/rotación.
- Contratos OpenSpec de proyectos y despacho: delta durable en las dos capacidades modificadas, conservando escenarios existentes no afectados.
- No se ejecutan migraciones que alteren proyectos existentes, no se elimina historial, no se toca #837, producción ni el orden FIFO.
