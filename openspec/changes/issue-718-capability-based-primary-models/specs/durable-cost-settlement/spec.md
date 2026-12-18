## ADDED Requirements

### Requirement: Invocation-attributable confirmed cost
The system SHALL associate confirmed usage cost with the invocation and its effective model and billing provider when the provider supplies verifiable attribution. When cost is absent, aggregated, or unverifiable, the system SHALL preserve an explicit unavailable reason and SHALL NOT infer invocation cost from an account balance or invent an amount.

#### Scenario: Provider confirms invocation cost
- **GIVEN** a completed stage invocation returns verifiable cost attributed to its effective model and billing provider
- **WHEN** usage is settled
- **THEN** the confirmed cost is recorded against that invocation with its attribution identity

#### Scenario: Only aggregate balance is available
- **GIVEN** a provider exposes an account balance but no verifiable cost for the invocation
- **WHEN** usage is settled
- **THEN** the invocation cost remains unavailable with a specific reason and the balance is not counted as its cost

#### Scenario: Provider omits usage
- **GIVEN** the invocation completes but the provider reports no attributable usage
- **WHEN** its result is recorded
- **THEN** the system records the model identity and an explicit cost-unavailable reason without fabricating a value
