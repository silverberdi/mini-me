## ADDED Requirements

### Requirement: Effective model and invocation cost by stage
For each observable stage invocation, the system SHALL present the effective model and billing-provider identity when available, and SHALL present confirmed invocation-attributable cost or an explicit reason it is unavailable. It SHALL distinguish missing evidence from zero cost and SHALL NOT use an aggregate balance as invocation cost.

#### Scenario: Confirmed cost is available
- **GIVEN** a stage has observed effective model and verified invocation cost
- **WHEN** the operator views its run details or cost chart
- **THEN** the model and confirmed cost are shown with their stage attribution

#### Scenario: Cost evidence is unavailable
- **GIVEN** a stage has no verifiable invocation-attributable cost
- **WHEN** the operator views its run details or cost chart
- **THEN** the model is shown when known and the missing-cost reason is explicit, without displaying an inferred amount
