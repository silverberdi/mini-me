## Why

En la vista de Trabajo Actual, la tarjeta de Complejidad asignada está ubicada dentro de la columna estrecha del encabezado junto a Etapa actual, provocando que textos largos de evidencia aplasten y deformen la cabecera del Run.

## What Changes

- Dejar únicamente la tarjeta de Etapa actual en la columna derecha del encabezado del Run.
- Mover la tarjeta de Complejidad asignada (`assigned-complexity-summary`) debajo del bloque de Ciclo de Apply (`activeApplyCycle`), aprovechando el ancho completo del contenedor.

## Capabilities

### New Capabilities

### Modified Capabilities

## Impact

- Frontend: `frontend/src/app/features/trabajo-actual/trabajo-actual.component.ts`.
