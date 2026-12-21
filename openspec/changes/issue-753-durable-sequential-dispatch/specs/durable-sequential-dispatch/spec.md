# Spec Delta

## Purpose

Define cómo el sistema entrega cada etapa de un Run mediante una unidad durable y recuperable, conservando la exclusión secuencial global y una proyección honesta del estado después de reinicios, pérdidas de notificaciones o resultados tardíos.

## ADDED Requirements

### Requirement: Durable sequential stage dispatch
El sistema SHALL persistir una unidad de despacho por Run, etapa e intento antes de entregarla al ejecutor y SHALL permitir como máximo una ejecución efectiva global en el modo secuencial vigente.

#### Scenario: Planner delivers one eligible stage
- **GIVEN** un Run activo tiene una única etapa elegible y no hay otra ejecución efectiva global
- **WHEN** el planificador procesa el estado durable
- **THEN** persiste la toma de esa etapa, la entrega al ejecutor y conserva la identidad de Run, etapa e intento sin esperar a que termine la llamada del agente

#### Scenario: Sequential capacity refuses a second stage
- **GIVEN** una etapa ya está en ejecución efectiva y otra etapa o Run queda elegible
- **WHEN** el planificador intenta procesar la segunda unidad
- **THEN** la deja en espera durable con una razón observable y no inicia ejecución paralela ni crea un segundo intento efectivo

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
- **GIVEN** una etapa quedó en `DISPATCH_WAITING` sin claim porque la capacidad secuencial estaba ocupada
- **WHEN** un ciclo posterior observa que la capacidad está disponible
- **THEN** selecciona esa etapa en orden FIFO, crea su claim durable y la entrega sin requerir una solicitud nueva

#### Scenario: Reconnect restores authoritative state
- **GIVEN** el canal de notificaciones se interrumpe o se pierde un aviso
- **WHEN** el listener se reconecta o llega el siguiente ciclo periódico
- **THEN** lee PostgreSQL, converge al estado durable del Run y no depende de una cola en memoria ni de polling global del navegador

### Requirement: External effects are reconciled before retry
Antes de reintentar un efecto externo, el sistema SHALL observar su resultado durable y externo cuando sea posible; si no puede determinar si la llamada fue aceptada, SHALL marcarla ambigua y no redispararla automáticamente.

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
