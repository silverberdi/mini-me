# Spec Delta

## MODIFIED Requirements

### Requirement: External effects are reconciled before retry

Antes de reintentar una solicitud externa de revisión, el sistema SHALL observar su intento durable y la evidencia externa disponible para la misma identidad de run, etapa, candidato/base, generación, ronda, partición e intento. Si la aceptación externa no puede determinarse, SHALL conservar el intento como ambiguo y bloquear el redespacho automático.

#### Scenario: Recoverable review result is adopted once
- **GIVEN** una revisión tiene intención durable y resultado o sesión recuperable con la misma identidad de solicitud
- **WHEN** el proceso se reinicia o pierde la conexión antes de persistir el resultado
- **THEN** la recuperación adopta ese resultado una sola vez, aplica el fence vigente y no emite otra solicitud externa

#### Scenario: Ambiguous review dispatch is not replayed
- **GIVEN** una revisión puede haber sido aceptada por el ejecutor o proveedor, pero no existe confirmación suficiente
- **WHEN** se ejecuta recuperación
- **THEN** el intento queda marcado como ambiguo con razón observable y no se reenvía sin la política de recuperación ya autorizada

#### Scenario: Confirmed external effect is not replayed
- **GIVEN** un intento previo tiene evidencia comprobable de un efecto externo confirmado
- **WHEN** la recuperación evalúa volver a entregar esa etapa
- **THEN** adopta el efecto confirmado, registra su referencia observable si existe y no emite una segunda llamada

#### Scenario: Provider outcome is ambiguous
- **GIVEN** el ejecutor cayó después de una llamada y el proveedor no permite determinar si la aceptó
- **WHEN** la recuperación intenta decidir el siguiente paso
- **THEN** conserva el intento como ambiguo, no redispara automáticamente el efecto y expone el diagnóstico o decisión humana disponible

#### Scenario: Recovery reconciles before successor delivery
- **GIVEN** el proceso propietario desapareció después de iniciar una posible mutación externa
- **WHEN** la recuperación evalúa un claim sucesor
- **THEN** observa primero los intentos y efectos externos, adopta los confirmados y bloquea el successor dispatch si el resultado sigue ambiguo

#### Scenario: Corrected candidate receives a distinct identity
- **GIVEN** existe un nuevo candidato con correcciones verificadas
- **WHEN** se solicita su revisión
- **THEN** la nueva solicitud usa una identidad propia y no reutiliza el resultado, coste o sesión del candidato anterior

## ADDED Requirements

### Requirement: Every review execution path is admitted durably

Toda revisión independiente SHALL persistir su identidad de solicitud y su intención de despacho antes de invocar Codex, Antigravity u OpenCode, incluyendo número de ronda y partición cuando apliquen.

#### Scenario: Duplicate wake-up does not duplicate a review request
- **GIVEN** dos ciclos observan la misma revisión elegible
- **WHEN** ambos intentan entregarla
- **THEN** solo una intención queda vigente y el otro ciclo adopta el estado durable sin invocar al proveedor
