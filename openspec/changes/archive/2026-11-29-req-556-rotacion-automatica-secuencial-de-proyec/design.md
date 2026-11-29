# Design

## Context

El cambio atraviesa el scheduler CLI, intake remoto, coordinación de runs, política de proyectos y la vista Angular Proyectos. La autoridad remota sigue siendo GitHub; PostgreSQL conserva solo la configuración y continuidad ya existentes. Las invariantes de recuperación, claim/fencing, capacidad, pausa diferida y cierre completo descritas por las specs base siguen vigentes.

El punto de sustitución identificado es la admisión FIFO directa al finalizar un run en `OrchestrationCoordinator`; el selector central del ciclo en `src/minime/cli/main.py` ya dispone de `orchestration_runs`, `execution_policy` y `scheduler_wakeup`. En UI existe `frontend/src/app/features/proyectos/proyectos.component.ts` con acciones de pausa, payload de política y un panel de detalle reutilizable.

## Goals / Non-Goals

**Goals:**

- Seleccionar un único issue por turno en una rueda circular determinista y recuperable.
- Reutilizar la exclusión global y el coordinador existentes, con pausa diferida e idempotencia.
- Persistir el modo global con el mínimo cambio compatible de configuración, OFF por defecto.
- Hacer visibles autorización y estado operativo, y convertir el detalle existente en modal accesible.
- Probar efectos reales en PostgreSQL y navegador, incluyendo errores y reinicio.

**Non-Goals:**

- No crear cola local, tabla/entidad/cursor de rotación, scheduler paralelo, ponderaciones, prioridades ni feature flags.
- No modificar el workflow nativo OpenSpec, el modelo de proveedores, onboarding administrativo ni despliegues.
- No cancelar runs efectivos ni reactivar automáticamente pausas creadas por OFF.

## Decisions

### 1. Selector circular en el scheduler existente

El scheduler construirá candidatos desde proyectos autorizados y preparados, ordenará por `project_id`, consultará el último proyecto en `orchestration_runs` y recorrerá la lista circular hasta una sola admisión. La selección se mantiene como decisión efímera derivada de autoridad existente; no se persiste un cursor. Esto evita una segunda fuente de verdad y permite recuperar tras reinicio.

Alternativas rechazadas: una cola/cursor en PostgreSQL (duplica GitHub y añade estado), round robin por orden de llegada (no determinista), y un nuevo scheduler (rompe la autoridad única).

### 2. Separar selección de admisión y cierre de run

`OrchestrationCoordinator` conservará la transición terminal y aplicará las pausas diferidas, pero devolverá el control al scheduler antes de cualquier nuevo issue. `RemoteRequestIntake` seguirá siendo la barrera final para `is_executor`, GitHub FIFO, bloqueo local y exclusión por proyecto. En modo OFF, la selección recibirá un único ejecutor autorizado por los controles existentes y usará el mismo camino.

Alternativa rechazada: llamar a `_admit_next_fifo_request` al completar; produce reentrada del mismo proyecto y esquiva la rueda.

### 3. Modo global y pausa no interruptiva en estado existente

Se añadirá solo la clave mínima de modo a la configuración operativa existente, con lectura compatible para instalaciones anteriores y valor OFF cuando falte. Las mutaciones usarán la transacción/endpoint de política ya existente. OFF conservará el run efectivo; para otros participantes escribirá la pausa diferida/efectiva mediante la autoridad existente y registrará la causa de modo sin borrar una pausa explícita. ON no hará rollback implícito.

Alternativa rechazada: nueva tabla de configuración o una feature flag genérica; ambas introducen infraestructura no requerida.

### 4. Modal reutilizando el detalle actual

Se aislará el contenido/formularios del detalle en el diálogo Angular existente o en el componente de diálogo ya disponible, con acciones directas detenidas por propagación para no abrirlo accidentalmente. El modal gestionará foco inicial, retorno de foco, Escape/cierre visible, altura máxima y scroll interno. La lista conservará filtros y posición porque el detalle no reemplazará la colección ni recargará la página completa.

Alternativa rechazada: una ruta nueva o duplicar formularios; contradiría la navegación aprobada y duplicaría validaciones.

### 5. Evidencia y concurrencia

Las pruebas backend cubrirán selección, FIFO, bloqueos, reinicio y dos intentos concurrentes contra la exclusión existente. Las pruebas UI usarán Playwright Chromium contra Angular servido, FastAPI y PostgreSQL efímero; cada caso capturará request, respuesta y efecto visible/persistido. No se presentarán mocks como E2E.

## Risks / Trade-offs

- [Cambio de política en instalaciones existentes] → lectura compatible y OFF por defecto; prueba de upgrade sin activar proyectos.
- [Run activo durante OFF] → mutación transaccional y aplicación solo en el siguiente punto de admisión; el run en vuelo no se cancela.
- [Reinicio entre selección y admisión] → revalidar estado dentro de la exclusión/intake; si la evidencia es ambigua, fail-closed.
- [Proyecto bloqueado consume una vuelta] → recorrer cada candidato una vez y usar `wakeup.wait` solo cuando no haya progreso.
- [Detalle con cambios sin guardar] → reutilizar las reglas existentes de cierre y exigir confirmación/retención según el componente actual; nunca descartar silenciosamente.

## Migration Plan

1. Añadir la lectura/escritura compatible del modo global y adaptar payloads sin cambiar datos de identidad ni onboarding.
2. Implementar selector y redirigir el cierre del coordinador; mantener temporalmente las invariantes existentes y retirar la llamada FIFO sustituida en el mismo Change.
3. Actualizar Proyectos y sus pruebas unitarias/Playwright; verificar reload, error y viewport.
4. Ejecutar validación OpenSpec y las suites acotadas en Apply/Verify. El rollback de código restaura el selector anterior; la configuración ausente sigue interpretándose como OFF. No se requiere migración destructiva ni despliegue productivo por este Change.

## Open Questions

Ninguna: el Issue fija orden por `project_id`, consulta durable del último run, OFF por defecto y reutilización del estado operativo existente.
