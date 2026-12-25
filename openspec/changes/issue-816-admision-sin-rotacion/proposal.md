# Proposal

## Why

El scheduler actual usa el selector de rotación para escoger un único proyecto cuando no hay un Run activo. En modo paralelo esto deja sin admisión a otros proyectos autorizados y, cuando ya existe actividad, la selección por pausa no filtra de forma explícita `is_executor`, por lo que un proyecto no autorizado puede entrar en la ronda.

El corte #816 debe hacer observable la admisión paralela por proyecto antes de continuar con los ciclos nativos de #818/#814/#815, reutilizando la autoridad durable de #753/#785.

## What Changes

- Seleccionar todos los proyectos activos, preparados, no pausados y autorizados con `execution_policy.is_executor=true` para el barrido paralelo.
- Mantener el orden determinista por `project_id`, incluir proyectos ociosos junto con proyectos con Runs activos y dejar que la admisión FIFO remota y el dispatcher durable existentes resuelvan cada proyecto.
- Excluir proyectos no autorizados sin crear una cola, scheduler o autoridad de admisión nuevos.
- Mantener sin cambios las cuotas, el respaldo secuencial explícito y la configuración histórica de rotación; no activar el scheduler, proveedores pagos, migraciones operativas ni despliegue.

## Capabilities

### New Capabilities

Ninguna.

### Modified Capabilities

- `sequential-project-rotation`: el modo normal paralelo selecciona todos los proyectos autorizados y no usa la rotación por turnos como compuerta de admisión.

## Impact

- `src/minime/cli/main.py`: selección de proyectos del scheduler existente.
- `src/minime/services/project_rotation_selector.py`: reutilización del filtro de autorización sin alterar `choose()` ni sus controles heredados.
- `tests/test_project_rotation_selector.py` y una prueba enfocada del scheduler: cobertura de proyectos autorizados/no autorizados, FIFO y re-barrido.
- No hay cambios de esquema, API pública, proveedor, cuota ni despliegue.
