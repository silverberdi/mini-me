# durable-sequential-dispatch Specification

## Purpose

Define cómo el sistema entrega cada etapa de un Run mediante una unidad durable y recuperable, conservando la exclusión secuencial dentro de cada proyecto, permitiendo el progreso paralelo de proyectos independientes y manteniendo una proyección honesta del estado después de reinicios, pérdidas de notificaciones o resultados tardíos.

## Requirements

### Requirement: Project-scoped admission contract
La admisión ordinaria SHALL usar `project_id` como ámbito de exclusión y FIFO: SHALL permitir como máximo un Run efectivo por proyecto, SHALL conservar el orden de los Runs dentro de ese proyecto y SHALL permitir que proyectos independientes progresen en paralelo. `max_global_jobs = 1` SHALL NOT actuar como cola transversal por defecto. Este Change no implementa cuotas por recurso compartido ni respaldo secuencial configurable; esas capacidades quedan fuera de #753.

#### Scenario: Project admission does not depend on another project
- **GIVEN** A tiene un Run efectivo y B tiene un Run elegible sin conflicto de recurso compartido
- **WHEN** se evalúa la admisión de B
- **THEN** B puede ser admitido sin esperar a A
- **AND** la claim, advisory key y FIFO usados para B no son los de A

### Requirement: Manual gate response survives capacity wait
Cuando una respuesta manual sea aceptada mientras el Run esté en `WAIT` por capacidad, el sistema SHALL persistir la acción, su huella del Run/gate y la intención de entrega; la recuperación SHALL reanudar esa misma respuesta una sola vez cuando la capacidad aplicable esté disponible, sin requerir otro POST.

#### Scenario: Persist and resume a manual response after capacity wait
- **GIVEN** el Run A está detenido en un gate humano y la capacidad de su proyecto está ocupada por otro Run
- **WHEN** la API acepta una respuesta manual válida para A
- **THEN** persiste la acción como aceptada con `run_id`, identidad del gate, huella y respuesta
- **AND** devuelve `ACCEPTED` sin ejecutar una segunda solicitud externa
- **WHEN** el proceso se reinicia o se pierde el aviso y la capacidad se libera
- **THEN** la recuperación entrega la respuesta persistida al gate correcto exactamente una vez
- **AND** no exige otro POST del operador

#### Scenario: Manual response is rejected when its authority changed
- **GIVEN** existe una respuesta manual persistida en espera
- **WHEN** el Run, gate, candidato o huella vigente no coincide con la acción aceptada
- **THEN** la recuperación no aplica la respuesta
- **AND** conserva la acción como rechazada/obsoleta con una razón observable y exige una nueva decisión humana

### Requirement: Durable sequential stage dispatch
El sistema SHALL persistir una unidad de despacho por proyecto, Run, etapa e intento antes de entregarla al ejecutor y SHALL permitir como máximo una ejecución efectiva por proyecto. Un límite global SHALL existir únicamente cuando corresponda a un recurso compartido explícitamente configurado; no SHALL imponer una cola FIFO global ni bloquear proyectos independientes por defecto.

#### Scenario: Planner delivers one eligible stage per project
- **GIVEN** un Run activo tiene una única etapa elegible y no hay otra ejecución efectiva en su proyecto
- **WHEN** el planificador procesa el estado durable
- **THEN** persiste la toma de esa etapa, la entrega al ejecutor y conserva la identidad de Run, etapa e intento sin esperar a que termine la llamada del agente

#### Scenario: Project capacity refuses a second stage
- **GIVEN** una etapa ya está en ejecución efectiva dentro de un proyecto y otra etapa o Run del mismo proyecto queda elegible
- **WHEN** el planificador intenta procesar la segunda unidad
- **THEN** la deja en espera durable con una razón observable y no inicia ejecución paralela dentro de ese proyecto ni crea un segundo intento efectivo

#### Scenario: Independent projects progress in parallel
- **GIVEN** el proyecto A tiene una etapa en ejecución y los proyectos B y C tienen etapas elegibles en sus propias colas
- **WHEN** el planificador evalúa B y C
- **THEN** puede admitir una etapa de B y una de C sin esperar a que termine A, sujeto únicamente a sus límites de proyecto y a recursos globales compartidos explícitamente configurados
- **AND** ningún evento de espera o reobservación de A SHALL cambiar el orden FIFO de B o C

#### Scenario: Every execution path is admitted durably
- **GIVEN** una solicitud nueva o un Run existente puede iniciar trabajo lento
- **WHEN** el planificador entrega trabajo al ejecutor
- **THEN** la admisión durable precede a toda invocación del coordinador, incluso cuando todavía no existe `target_run_id`, y el planificador no encadena otra etapa dentro de la misma llamada

#### Scenario: Repeated wake-up is harmless
- **GIVEN** dos notificaciones iguales o dos ciclos de planificación observan la misma etapa elegible
- **WHEN** ambos intentan entregarla
- **THEN** solo una toma permanece vigente y el otro ciclo adopta el estado durable sin duplicar la entrega

### Requirement: Fenced ownership prevents stale completion
Cada toma SHALL tener propietario vigente y fencing monotónico; una finalización de un ejecutor que perdió la toma SHALL ser rechazada como actualización vigente.

#### Scenario: Current owner completes
- **GIVEN** el propietario vigente conserva su toma no expirada
- **WHEN** entrega un resultado con la identidad de Run, etapa e intento esperada
- **THEN** el sistema registra fin, resultado y evidencia del mismo intento y puede habilitar la siguiente decisión secuencial

#### Scenario: Late predecessor cannot overwrite
- **GIVEN** el lease anterior expiró y otro propietario obtuvo un fencing superior
- **WHEN** el ejecutor anterior intenta guardar fin, resultado o avanzar el Run
- **THEN** la escritura no reemplaza el estado vigente, el resultado tardío queda rechazado o como evidencia no autoritativa y el propietario actual permanece intacto

### Requirement: Restart and notification-loss recovery
El sistema SHALL redescubrir despachos pendientes al iniciar y en ciclos periódicos desde PostgreSQL; las notificaciones son avisos y su pérdida o reconexión no puede perder trabajo durable.

#### Scenario: Recover an orphaned executor
- **GIVEN** existe una etapa tomada sin finalización y el proceso propietario está comprobablemente ausente
- **WHEN** el planificador de recuperación vuelve a leer el Run y la toma
- **THEN** registra la recuperación observable, obtiene un fencing sucesor para la misma identidad y continúa solo después de reconciliar el intento anterior

#### Scenario: Live or indeterminate owner fails closed
- **GIVEN** la toma está activa o la evidencia del proceso propietario es viva, desconocida o insuficiente
- **WHEN** se evalúa la recuperación
- **THEN** no se abandona, limpia ni redispara la etapa y se conserva una razón observable para la posterior reconciliación

#### Scenario: Waiting work is rediscovered after capacity changes
- **GIVEN** una etapa quedó en `DISPATCH_WAITING` sin claim porque la capacidad de su proyecto estaba ocupada
- **WHEN** un ciclo posterior observa que la capacidad está disponible
- **THEN** selecciona esa etapa en el FIFO de su proyecto, crea su claim durable y la entrega sin requerir una solicitud nueva

#### Scenario: Reobserving a wait preserves project FIFO
- **GIVEN** A1 y A2 esperan en el mismo proyecto y A1 vuelve a ser observado sin cambiar `stage`, generación o candidato
- **WHEN** el planificador reconstruye la cola después de una notificación duplicada o reinicio
- **THEN** A1 conserva su posición anterior delante de A2 y la reobservación no actualiza artificialmente su antigüedad

#### Scenario: Reconnect restores authoritative state
- **GIVEN** el canal de notificaciones se interrumpe o se pierde un aviso
- **WHEN** el listener se reconecta o llega el siguiente ciclo periódico
- **THEN** lee PostgreSQL, converge al estado durable del Run y no depende de una cola en memoria ni de polling global del navegador

### Requirement: External effects are reconciled before retry

Antes de reintentar un efecto externo, el sistema SHALL observar su resultado durable y externo cuando sea posible; si no puede determinar si la llamada fue aceptada, SHALL marcarla ambigua y no redispararla automáticamente. Esta garantía aplica a todas las etapas y efectos, incluidas las revisiones independientes.

#### Scenario: Confirmed external effect is not replayed
- **GIVEN** un intento previo tiene evidencia comprobable de PR, publicación, consumo u otro efecto externo confirmado
- **WHEN** la recuperación evalúa volver a entregar esa etapa
- **THEN** adopta el efecto confirmado, registra su referencia observable si existe y no emite una segunda llamada

#### Scenario: Provider outcome is ambiguous
- **GIVEN** el ejecutor cayó después de una llamada y el proveedor no permite determinar si la aceptó
- **WHEN** la recuperación intenta decidir el siguiente paso
- **THEN** conserva el intento como ambiguo, no redispara automáticamente el efecto y expone el diagnóstico o decisión humana realmente disponible

#### Scenario: Recovery reconciles before successor delivery
- **GIVEN** el proceso propietario desapareció después de iniciar una posible mutación externa
- **WHEN** la recuperación evalúa un claim sucesor
- **THEN** observa primero los intentos y efectos externos, adopta los confirmados y bloquea el successor dispatch si el resultado sigue ambiguo

#### Scenario: Confirmed failed attempt can recover validly
- **GIVEN** la etapa anterior terminó con un fallo confirmado antes de producir un efecto externo aceptado
- **WHEN** la política existente permite recuperar la misma etapa
- **THEN** crea un intento correlacionado y entrega una sola vez sin duplicar el intento fallido ni omitir su evidencia

### Requirement: Honest dispatch and recovery projection
La API y «Trabajo actual» SHALL mostrar el estado persistido de la etapa como espera de despacho, ejecución, recuperación, reconciliación o decisión humana solo cuando exista evidencia correspondiente.

#### Scenario: Waiting stage is visible
- **GIVEN** una etapa está elegible pero no tiene propietario de ejecución por exclusión secuencial o capacidad
- **WHEN** el operador consulta el Run
- **THEN** ve espera de despacho y la razón durable observada, sin mostrar agente activo ni temporizador ficticio

#### Scenario: Recovery and reconciliation are visible
- **GIVEN** una etapa fue recuperada o su intento terminó de reconciliarse
- **WHEN** el operador consulta «Trabajo actual» o la API después de una actualización reactiva
- **THEN** ve el estado durable, el intento y tiempos/identidad de recurso o modelo solo cuando fueron observados, distinguiendo recuperación histórica de ejecución activa

#### Scenario: Missing evidence remains unavailable
- **GIVEN** no existe evidencia durable de inicio, fin, identidad efectiva, liquidación o efecto externo
- **WHEN** se proyecta el Run
- **THEN** el campo se muestra como no disponible o sin detalle disponible y el sistema no inventa duración, atribución, monto, progreso ni entrega exactamente una vez

#### Scenario: Durable dispatch projection survives reconnect
- **GIVEN** existe evidencia persistida de espera, ejecución o recuperación
- **WHEN** el navegador pierde y restablece el SSE
- **THEN** la proyección vuelve a mostrar el estado durable, incluido el despacho, sin depender de un evento sintético ni de un temporizador local

### Requirement: Proven pre-dispatch capacity failure is retryable

When the selected provider rejects capacity before its CLI is invoked, the system SHALL close the native stage invocation and dispatch action as a failed preflight with explicit evidence that no external invocation was started, SHALL release the durable claims, and SHALL preserve the Run-bound recovery path. It SHALL NOT classify that proven pre-dispatch refusal as an ambiguous external effect. Failures after invocation begins remain subject to the existing ambiguous-effect rules.

#### Scenario: Capacity refusal before CLI invocation

- **GIVEN** a Run-bound stage dispatch has been durably admitted
- **WHEN** provider capacity preflight rejects the stage before the CLI process starts
- **THEN** the stage invocation and dispatch action are durably closed as failed with `preflight_failure_proven`
- **AND** both claims are released
- **AND** a later native recovery authorization can retry the same Run/candidate without an observe-before-repeat block
- **AND** no CLI invocation is emitted by the failed attempt

### Requirement: Independent review dispatch has durable request identity

Toda revisión independiente SHALL persistir su identidad de solicitud y su intención de despacho antes de invocar Codex, Antigravity u OpenCode, incluyendo run, etapa, candidato/base, generación, ronda, partición e intento cuando apliquen.

#### Scenario: Duplicate wake-up does not duplicate a review request
- **GIVEN** dos ciclos observan la misma revisión elegible
- **WHEN** ambos intentan entregarla
- **THEN** solo una intención queda vigente y el otro ciclo adopta el estado durable sin invocar al proveedor

#### Scenario: Review result is reconciled before retry
- **GIVEN** una revisión tiene una intención durable y puede existir resultado, sesión o evidencia recuperable con la misma identidad
- **WHEN** el proceso se reinicia o pierde la conexión antes de persistir el resultado
- **THEN** la recuperación reconcilia primero, adopta el resultado una sola vez si es válido y bloquea el redespacho si sigue ambiguo

#### Scenario: Corrected candidate receives a distinct identity
- **GIVEN** existe un nuevo candidato con correcciones verificadas
- **WHEN** se solicita su revisión
- **THEN** la nueva solicitud usa una identidad propia y no reutiliza el resultado, coste o sesión del candidato anterior

### Requirement: Version updates preserve live and pending runs

Una actualización compatible SHALL conservar los Runs de la versión anterior en revisión activa, espera de gate o pendientes, incluidos IDs, candidato, checkpoints, reservas, Job, claims, fence, estado, resultados y FIFO. El uso histórico desconocido SHALL seguir siendo desconocido y no cero.

#### Scenario: Active review survives version update
- **GIVEN** existe un Run anterior en revisión activa con claim/fence y checkpoint persistidos
- **WHEN** se actualiza el código compatible
- **THEN** conserva su identidad, candidato, estado, claim/fence, reserva y resultados sin cancelarlo, reiniciarlo, bloquearlo ni reemitir su solicitud por el solo cambio de versión

#### Scenario: Gate-waiting and pending work survive version update
- **GIVEN** existen Runs anteriores esperando un gate o pendientes en FIFO
- **WHEN** se actualiza el código compatible
- **THEN** conserva su posición, IDs, checkpoints y decisión pendiente, y los nuevos ciclos usan el contrato actualizado sin alterar el orden

#### Scenario: Promotion requiring process restart uses a safe boundary
- **GIVEN** la forma de promoción exige reiniciar un proceso
- **WHEN** se prepara la actualización
- **THEN** espera un límite seguro entre runs/etapas con evidencia durable y no promete hot deploy ni interrumpe una invocación activa sin evidencia de cierre
