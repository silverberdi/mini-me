# Design

## Context

El estado actual mezcla dos conceptos: autorización individual (`execution_policy.is_executor`) y un flag histórico `rotation_enabled`. La UI de Proyectos todavía lee ese flag y publica cambios globales; la API delega en `ProjectService.set_rotation_enabled`, que escribe todos los proyectos y puede cambiar pausas/autorizaciones. El scheduler paralelo ya usa `ProjectRotationSelector.parallel_authorized_projects` y filtra por `is_executor`, sin leer el flag global. Véanse `proposal.md` y los dos deltas de `specs/` para el contrato observable.

El inventario de retiro cubre:

| Consumidor/escritor obsoleto | Acción | Evidencia requerida |
| --- | --- | --- |
| Template y `isRotationEnabled()`/`toggleRotation()` en `proyectos.component.ts` | Retirar | E2E focalizada no encuentra el control ni la URL |
| `POST /api/v1/system/rotation` en `api/app.py` | Retirar la ruta | Prueba HTTP focalizada confirma ruta no disponible y cero mutaciones |
| `ProjectService.set_rotation_enabled` y su lectura global de políticas | Retirar; conservar mutación individual | Pruebas A/B sobre estados, pausas y runs |
| `rotation_enabled` en selector, defaults, modelo/proyección y fixtures | Retirar solo de la semántica ejecutable; conservar datos históricos sin reescritura | Tests de admisión con valores legado divergentes |
| E2E/unit tests del selector global y contrato UI obsoleto | Reemplazar por regresiones de retiro | Suites acotadas del Change pasan después de eliminar |

## Goals / Non-Goals

**Goals:**

- Dejar una sola autoridad activa para participación: `is_executor`, junto con estado administrativo, pausa efectiva/global y capacidad existente.
- Retirar completamente la ruta y los handlers globales para que no exista una mutación silenciosa de todos los proyectos.
- Mantener AG Grid, creación, modal, `Activo`, FIFO por proyecto, admisión paralela, cupos compartidos, runs activos e historial persistido.
- Probar el comportamiento real en navegador y en la API/servicios con escenarios de éxito, rechazo y no-regresión.

**Non-Goals:**

- No migrar, normalizar ni borrar columnas/valores históricos de `rotation_enabled` por esta edición.
- No alterar la pausa global legítima, `is_executor`, capacidad compartida, scheduler, FIFO, #837, producción o despliegues.
- No introducir otro selector, modo secuencial, tabla, endpoint de compatibilidad ni nueva abstracción.

## Decisions

### 1. Retirar la semántica global, no reinterpretar los datos

Se eliminarán escritores y consumidores activos de `rotation_enabled`; los registros existentes no se reescribirán ni se usarán para inferir autorización o pausa. Esto evita que una limpieza de configuración cambie proyectos o runs por sorpresa. Se consideró conservar el endpoint como no-op, pero se descarta porque la precisión del Issue exige que una llamada retirada no pueda tener efecto y una ruta muerta mantendría una superficie operativa engañosa.

### 2. Reusar la selección paralela existente

La admisión continuará llamando a la selección paralela basada en `is_executor`, estado, pausa, preparación y capacidad. No se cambiará el orden FIFO ni se añadirá una cola/cursor. Se consideró reemplazar el selector por lógica inline, pero se descarta para evitar duplicar la regla de admisión y ampliar el diff.

### 3. Separar retiro UI de controles legítimos

El encabezado perderá únicamente el checkbox y sus manejadores; se conservarán los bindings de creación, AG Grid, modal, indicadores `effective_pause`/`global_pause` y `Activo`. La prueba de navegador observará ausencia del literal/checkbox, ausencia de la request retirada y operación de `Activo` con respuesta confirmada.

### 4. Retiro y regresión en el mismo candidato

Primero se actualizarán las pruebas focalizadas para expresar el contrato nuevo, luego se retirarán los consumidores y se ejecutarán de nuevo después de la eliminación. No se declarará compatibilidad mediante mocks o una respuesta sintética: la ruta HTTP, el almacenamiento de políticas y la admisión deberán observarse con sus efectos.

### 5. Sin migración durable

No se necesita migración Alembic porque el cambio no elimina columnas ni transforma proyectos existentes. Si el inventario del candidato revela que algún dato legado aún tiene un consumidor legítimo no identificado, el Apply deberá detenerse y actualizar este Change antes de retirarlo; no se conservará una ruta alcanzable con `RETAIN-WITH-REASON` sin una autoridad explícita.

## Risks / Trade-offs

- [Riesgo] Algún consumidor dinámico del endpoint o del flag no aparezca en la búsqueda estática → Mitigación: inspección de rutas/configuración y prueba HTTP focalizada antes y después del retiro.
- [Riesgo] Una edición de `Activo` afecte por error a otro proyecto → Mitigación: pruebas A/B con estados y valores legado distintos, comprobando snapshots de ambos y de runs.
- [Riesgo] Una regresión ociosa elimine la pausa global de seguridad → Mitigación: escenario API/UI explícito sobre `global_pause` y `effective_pause`, sin tocar su fuente.
- [Riesgo] Tests históricos esperen el selector eliminado → Mitigación: retirar solo fixtures/contratos obsoletos del alcance y conservar las pruebas de admisión paralela/FIFO que sigan describiendo comportamiento vigente.

## Migration Plan

1. Durante Apply, verificar consumidores estáticos y actualizar las pruebas focalizadas solicitadas por este Change.
2. Retirar UI, endpoint, método y dependencias obsoletas; no ejecutar migración de datos ni despliegue.
3. Ejecutar pruebas unitarias/API acotadas y la spec E2E de Proyectos en entorno privado; repetirlas tras el retiro y registrar invocación, resultado y efectos.
4. Rollback técnico: revertir el candidato mediante el flujo Git/OpenSpec autorizado si la verificación falla. No reactivar manualmente el endpoint ni alterar datos existentes.
