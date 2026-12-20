## ADDED Requirements

### Requirement: Reviewer independence by canonical model identity
When independent review is required, the configured reviewer SHALL have a canonical effective model identity distinct from both thinking and execution identities, including aliases that resolve to the same model. Thinking and execution MAY share a model, and all roles MAY use the same billing provider. Profile save and pre-dispatch eligibility SHALL reject a reviewer identity collision with a specific reason.

#### Scenario: Reviewer alias resolves to a primary model
- **GIVEN** the reviewer uses an alias that resolves to the thinking or execution model identity
- **WHEN** the profile is saved or review is prepared
- **THEN** the profile or review is rejected as non-independent before reviewer invocation

#### Scenario: Roles share billing provider but not reviewer model
- **GIVEN** thinking, execution, and reviewer use integrations billed by the same provider while the reviewer's canonical model differs from both author models
- **WHEN** the profile is validated
- **THEN** reviewer independence is accepted

#### Scenario: Thinking and execution share a model
- **GIVEN** thinking and execution resolve to the same canonical model and the reviewer resolves to another model
- **WHEN** the profile is validated
- **THEN** the shared author model is accepted and the independent reviewer remains eligible
