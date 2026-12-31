# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
