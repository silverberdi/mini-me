# stage-transition-push-dedup Specification

## Purpose

Garantizar que las notificaciones Web Push de categoría `stage_transitions` solo se emitan ante una transición durable comprobable, se deduplicen por identidad de transición entre barridos o reinicios y muestren nombres legibles de etapa.

## Requirements

### Requirement: Evidencia durable y deduplicación para avisos de avance de etapa
El emisor de notificaciones Web Push de categoría `stage_transitions` SHALL exigir un `OrchestrationRun` persistido y una transición durable comprobable antes de emitir, y SHALL deduplicar por identidad de transición persistida entre barridos y reinicios sin afectar etapas reales nuevas, avisos `human_required` ni `terminal_outcomes`. Además, SHALL formatear la etapa con su etiqueta legible (por ejemplo `Admisión` para `ADMITTED`).

#### Scenario: Barridos sin transición real
- **GIVEN** un proyecto sin `OrchestrationRun` persistido o sin transición comprobable
- **WHEN** se repite el resultado de admisión en varios barridos
- **THEN** no se emite ningún aviso Web Push de categoría `stage_transitions`.

#### Scenario: Reentrega de una transición persistida tras reinicio
- **GIVEN** una admisión duradera persistida y un destino Web Push controlado
- **WHEN** el emisor procesa la misma transición repetida y después de un reinicio simulado
- **THEN** llega como máximo un aviso de esa transición a la suscripción con la etiqueta `Admisión`
- **AND** no aparece el nombre interno `OrchestrationStage.ADMITTED`.

#### Scenario: Nueva etapa sí genera aviso y se preservan otras categorías
- **GIVEN** un `OrchestrationRun` cuya transición inicial `ADMITTED` ya fue notificada
- **WHEN** el `OrchestrationRun` avanza a una etapa nueva real (por ejemplo `EXPLORING`) o emite un aviso `human_required` o `terminal_outcomes`
- **THEN** la etapa nueva genera su propio aviso `stage_transitions`
- **AND** la aprobación pendiente (`human_required`) y el resultado terminal (`terminal_outcomes`) conservan su emisión actual.
