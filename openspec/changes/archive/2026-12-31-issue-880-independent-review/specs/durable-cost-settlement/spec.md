# Spec Delta

## ADDED Requirements

### Requirement: Usage and cost are reconciled from authentic evidence

El sistema SHALL distinguir tamaño de payload, estimación, reserva, uso observado, coste derivado y liquidación. Solo el uso o coste auténticamente reportado por el proveedor o CLI podrá liquidarse como real; los límites conservadores no SHALL presentarse como tokens consumidos ni coste facturado.

#### Scenario: Conservative reservation is not reported as usage
- **GIVEN** una reserva usa el tamaño de bytes del body o el máximo de salida
- **WHEN** se muestra o agrega consumo
- **THEN** esos valores aparecen como estimación/reserva y no como tokens reales

#### Scenario: Provider usage settles once
- **GIVEN** una respuesta o reconciliación contiene uso y coste verificables para una identidad de generación
- **WHEN** se importa o procesa dos veces
- **THEN** el ledger conserva una única liquidación idempotente y la evidencia de origen

#### Scenario: Missing usage remains unresolved
- **GIVEN** la invocación terminó sin uso verificable o con respuesta ambigua
- **WHEN** se actualiza el estado financiero
- **THEN** la exposición permanece explícitamente no resuelta, sin inventar cero tokens, coste ni datos de caché

### Requirement: Review telemetry preserves privacy and attribution

La telemetría de revisión SHALL conservar proyecto, run, etapa, ronda, partición, intento, candidato/base, ejecutor, proveedor/modelo canónico, correlaciones, timestamps, duración, categorías de contexto, tamaños y hashes observables, sin persistir prompts completos, respuestas de herramientas, código, credenciales ni secretos.

#### Scenario: Safe request record is queryable
- **WHEN** una revisión se despacha, completa, falla o recupera
- **THEN** su registro permite contar solicitudes y atribuir evidencia por identidad durable, mostrando campos desconocidos como no disponibles

#### Scenario: Sensitive content is excluded
- **WHEN** se registra una métrica de contexto o una correlación externa
- **THEN** el registro contiene solo metadatos sanitizados, hashes y tamaños, nunca contenido privado o secreto
