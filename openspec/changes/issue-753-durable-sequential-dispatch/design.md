# Design

## Context

El contrato de este Change está en `proposal.md` y `specs/durable-sequential-dispatch/spec.md`. El código ya tiene Runs y stage events en PostgreSQL, claims con lease/fencing, `external_action_attempts`, un listener de `NOTIFY` con reconexión y una proyección de invocación activa. La API, sin embargo, crea una tarea que llama a `NativeOrchestrationCoordinator.execute_project_request()` y ese coordinador recorre la ejecución completa; `RunRecoveryService` descubre y reclama Runs, pero el startup actual vuelve a crear tareas de ejecución. El diseño debe corregir esa frontera sin crear una cola paralela de tickets ni reimplementar OpenSpec.

## Goals / Non-Goals

**Goals:**

- Hacer durable la unidad `Run + etapa + candidato + intento` y su propietario antes de invocar al ejecutor.
- Mantener una autoridad de admisión secuencial por proyecto, con FIFO estable y como máximo una ejecución efectiva por proyecto.
- Permitir que proyectos independientes avancen en paralelo; modelar cualquier límite global separado como capacidad de un recurso compartido, nunca como la cola FIFO de todos los proyectos.
- Persistir y reanudar respuestas manuales aceptadas durante `WAIT` sin repetir POST ni aplicar una respuesta a otro Run o gate.
- Hacer que wake-up, ciclo periódico y recuperación de startup lean la misma autoridad PostgreSQL y sean idempotentes.
- Fijar fencing en toma, heartbeat, resultado y liberación; preservar resultados tardíos solo como evidencia no autoritativa.
- Reutilizar el runner nativo y las proyecciones/SSE existentes, exponiendo únicamente hechos observados.
- Permitir rollback de esquema y de comportamiento sin borrar Runs, intentos ni evidencia histórica.

**Non-Goals:**

- No crear una segunda cola de tickets, un runner de agentes nuevo, un scheduler de scoring ni una política nueva de costos. El paralelismo entre proyectos es parte de este Change; no se habilita paralelismo de dos Runs dentro del mismo proyecto.
- No prometer exactamente una vez para PR, publicación, consumo o cualquier mutación externa.
- No cambiar la semántica humana de gates ni el contrato de OpenSpec nativo.
- No desplegar, reiniciar el scheduler, llamar proveedores facturables ni cambiar la UI a una tabla multiproyecto.

## Decisions

### 1. Usar el registro durable existente como cola de trabajo por etapa

La fuente de trabajo será la combinación de proyecto, Run, stage events y el registro de claim/attempt existente, con un identificador determinista de proyecto, Run, etapa, generación y candidato. El planificador consultará pendientes agrupados por proyecto y ordenados por FIFO dentro de cada grupo; escribirá una toma antes de entregar la etapa; el ejecutor recibirá solo esa identidad y devolverá el resultado a través de la misma frontera.

Alternativa descartada: introducir una tabla o cola nueva de tickets. Duplicaría la autoridad remota de GitHub y violaría el contrato; también haría que la recuperación tuviera dos fuentes que reconciliar.

### 2. El claim de despacho será por etapa, no solo por Run

Se reutilizará `RecoveryClaim` y su fencing monotónico, pero la clave canónica de la toma será `project/run/etapa/generación/candidato`. La transacción corta de toma comprobará el límite del proyecto, el estado actual del Run, el gate y la ausencia de una toma no expirada; después persistirá el intento y el evento de inicio. La llamada lenta del agente ocurrirá fuera de la transacción. Resultado, heartbeat y liberación usarán CAS contra propietario, token y lease. La coordinación de proyectos distintos no compartirá una claim global de FIFO; una capacidad global opcional se evaluará como recurso separado.

Alternativa descartada: confiar en el semáforo local del API. No coordina procesos independientes ni sobrevive al reinicio; además el código declara `_RUN_WORKER_LIMIT = 2` mientras el contrato de concurrencia exige una ejecución global efectiva.

### 3. Separar planificación, entrega y ejecución conservando el runner nativo

El planificador decidirá `WAIT`, `DISPATCH` o `RECOVER` por proyecto y terminará su ciclo después de registrar la decisión/intent y entregar como máximo una etapa por proyecto. El ejecutor continuará usando el coordinador y los workflows nativos de OpenSpec, pero no será invocado desde el bucle que selecciona la siguiente etapa ni mantendrá la toma de planificación durante I/O lento. Una finalización válida habilitará el siguiente ciclo mediante wake-up post-commit; no se encadenará una segunda etapa dentro de la misma llamada lenta. La planificación de A no podrá retener el ciclo de B o C.

Alternativa descartada: dividir cada workflow OpenSpec en un runner nuevo. Eso duplicaría la semántica oficial y ampliaría el Change más allá del Issue.

La frontera debe aplicarse también a solicitudes que aún no tienen `target_run_id`: primero se crea o identifica el Run durable y se admite exactamente una etapa; ninguna ruta puede llamar directamente a `execute_project_request()` para recorrer el workflow completo sin claim. La finalización libera la unidad y despierta el siguiente ciclo.

### 4. Tratar `NOTIFY` como acelerador y PostgreSQL como autoridad

El listener existente seguirá reconectando y coalesciendo avisos. Cada reconexión y tick periódico ejecutará una reconciliación desde los Runs/claims/events persistidos. El wake-up se publicará después del commit asociado; una transacción revertida no producirá trabajo ejecutable. El startup hará una lectura/recuperación durable, no una tarea basada solo en una lista en memoria.

Alternativa descartada: conservar una cola en memoria como respaldo. Perdería trabajo en reinicios y haría que un aviso perdido alterara el resultado.

### 5. Reconciliar efectos externos antes de cualquier reintento

Los intentos externos existentes conservarán `EXECUTING`, resultado, referencia remota, `AMBIGUOUS` y evidencia de liquidación cuando exista. La recuperación observará primero el estado remoto soportado por el adaptador y el estado durable. Si el adaptador no puede distinguir aceptado de no aceptado, la unidad permanecerá ambigua y visible para intervención; no se emitirá una segunda llamada automática.

Alternativa descartada: reintentar después de todo lease expirado. El lease solo prueba propiedad local, no que el proveedor remoto no haya ejecutado el efecto.

La recuperación no puede entregar un claim sucesor antes de ejecutar la observación de efectos del intento anterior. El resultado de esa observación forma parte de la decisión `RECOVER`, `WAIT` o `DISPATCH`; un resultado ambiguo conserva el fencing anterior como evidencia y no autoriza replay.

### 6. Derivar «Trabajo actual» de evidencia, no de la etapa

La API compondrá el estado de despacho desde el intento y los eventos emparejados de inicio/fin, junto con la razón de espera o recuperación persistida. La PWA reutilizará el ciclo SSE y, tras reconectar, volverá a cargar la proyección autoritativa del Run. Un evento de recuperación cerrado se mostrará como histórico; no activará temporizador ni agente en ejecución.

Alternativa descartada: inferir `RUNNING` desde `current_stage`. Ya existe una spec que prohíbe inferir actividad, proveedor, modelo o progreso sin evidencia de invocación.

### 7. Orden FIFO y aislamiento entre proyectos

La proyección de pendientes conservará la primera observación durable de una identidad `(project_id, run_id, stage, generation, candidate)` y no sustituirá su antigüedad por cada `DISPATCH_WAITING` repetido. La selección será FIFO por proyecto; los locks/advisory keys de admisión de proyectos distintos serán independientes. Las pruebas deberán demostrar A ejecutando mientras B y C progresan, y dos Runs del mismo proyecto esperando en orden.

Alternativa descartada: mantener `dispatch:global:sequential` como autoridad única. Eso hace que un Run de A bloquee B y C y contradice el paralelismo entre proyectos.

### 8. Migración conservadora y consumidores

Primero se mapearán los campos que ya representan intento y fencing. Si falta una columna durable para la identidad de etapa, se añadirá a la tabla existente de eventos/attempts con valor nullable para filas históricas y una migración reversible; no se eliminarán registros anteriores. Los escritores actuales del coordinador, startup, scheduler wake-up y endpoints de supervisión se migrarán juntos para evitar dos autoridades. Se retirará únicamente la ruta que ejecuta el Run completo desde el bucle de planificación y el límite local contradictorio, después de que el nuevo dispatcher esté cubierto por pruebas.

### 9. Frontera con Issue #754

Este Change es responsable de la autoridad durable de admisión y recuperación: un FIFO y un límite de Run efectivo por proyecto, más la separación entre proyectos. #754 será responsable del ciclo completo en paralelo, la configuración operativa de recursos globales y la proyección multiproyecto del dashboard. #753 no crea un segundo scheduler para #754 ni inventa una capacidad global: si un recurso compartido aún no está configurado, su estado es `NOT_CONFIGURED`/`WAIT`, no una serialización global silenciosa.

### 10. Respuesta manual pendiente de capacidad

La acción de gate aceptada se tratará como una intención durable independiente de la notificación. La recuperación consultará la acción pendiente, validará exactamente `run_id`, etapa, gate, candidato y huella contra el Run actual, y solo entonces entregará la respuesta al coordinador mediante la misma autoridad de despacho. Una acción aplicada se marca consumida de forma CAS/idempotente; una acción obsoleta queda visible y no se reinterpreta.

## Risks / Trade-offs

- [Riesgo] Un cambio de proceso entre la toma y la invocación puede dejar un intento `EXECUTING` → Mantener el intent durable, probar ausencia del proceso, reconciliar efectos externos y solo entonces adquirir fencing sucesor.
- [Riesgo] Una tarea lenta puede superar el lease → Ejecutar heartbeat periódico durante toda la entrega, con fencing CAS antes de cada mutación autoritativa y resultado terminal.
- [Riesgo] Un proveedor no ofrece consulta fiable del efecto → Marcar `AMBIGUOUS`, bloquear el redisparo automático y proyectar el diagnóstico/acción humana disponible.
- [Riesgo] Wake-ups duplicados o perdidos → Usar clave idempotente y lectura periódica de PostgreSQL; el listener nunca será la única fuente.
- [Riesgo] La migración puede encontrarse con datos históricos incompletos → Mantener campos opcionales para historia, etiquetar evidencia no disponible y fallar cerrado ante identidad actual incompleta.
- [Riesgo] La ruta existente permite dos tareas API locales → Eliminar la dependencia de ese semáforo como autoridad y demostrar con dos sesiones PostgreSQL que solo una toma/ejecución efectiva progresa por proyecto, mientras proyectos distintos pueden progresar en paralelo.
- [Riesgo] Un lock global residual serializa proyectos sin intención → Retirar la claim global de FIFO, derivar locks por `project_id` y probar explícitamente que la actividad de A no cambia la admisión ni el orden de B/C.
- [Riesgo] El contrato vigente y comentarios heredados describen startup de forma distinta → Tratar `docs/CONTRATO_RECTOR.md` y el Issue como autoridad, conservar la contradicción en evidencia y no ejecutar startup/scheduler durante la planificación.

## Migration Plan

1. Implementar el modelo de identidad, toma y resultado sobre los registros existentes y añadir únicamente la migración reversible que la inspección de esquema demuestre necesaria.
2. Ejecutar pruebas PostgreSQL acotadas del Change para concurrencia, fencing, recuperación, ambigüedad, wake-up y proyección; sin proveedores facturables.
3. Activar la ruta separada de planificación/ejecución en el proceso del Change y conservar una lectura compatible de Runs históricos.
4. Si la verificación falla, revertir el dispatcher y la migración en el mismo candidato, preservando los registros; no hacer reparación manual SQL como parte del flujo normal.

5. Tras una corrección de Verify, congelar un nuevo SHA, demostrar la ruta de espera FIFO, heartbeat/fencing, reconciliación previa y wake-up PostgreSQL real; después ejecutar nuevamente Verify nativo.

## Open Questions

No quedan preguntas que cambien el alcance o el contrato. La forma exacta de una columna adicional depende de la inspección de esquema durante Apply; si el modelo existente ya contiene la identidad necesaria, no se añadirá ninguna.
