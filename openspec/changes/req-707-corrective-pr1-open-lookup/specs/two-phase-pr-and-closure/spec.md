## ADDED Requirements

### Requirement: Apertura de PR1 sin reutilizar PRs cerrados o fusionados previos
Cuando un Run entre a `PR1_PENDING` para abrir PR1, el coordinador y el adaptador GitHub SHALL buscar únicamente PRs abiertos (`state="open"`) antes de crear el PR1, sin reutilizar PRs `closed` o `MERGED` de rondas previas sobre la misma rama. Si ya existe un PR abierto para esa rama y base, SHALL reutilizarlo o reportar conflicto de `head_sha` de forma idempotente; los flujos de cierre documental (`doc-close`) SHALL conservar la detección de PRs ya fusionados.

#### Scenario: Rama con PR1 previo fusionado o cerrado abre un nuevo PR1
- **WHEN** una rama tuvo un PR1 previo `MERGED` o `closed` y el Run entra a `PR1_PENDING` con un nuevo `candidate_sha`
- **THEN** `mini me` busca solo PRs `open`, no reutiliza el PR previo cerrado/fusionado y crea un nuevo PR1 abierto para el candidato vigente

#### Scenario: Rama con PR1 correctivo ya abierto lo reutiliza idempotentemente
- **WHEN** el PR1 correctivo ya fue creado en estado `open` para el mismo `candidate_sha` y el ciclo se reintenta
- **THEN** `mini me` reutiliza ese PR abierto sin crear un duplicado
