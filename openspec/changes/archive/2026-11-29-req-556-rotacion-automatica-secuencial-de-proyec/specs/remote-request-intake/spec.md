# Spec Delta

## ADDED Requirements

### Requirement: Automatic intake requires project participation
Remote request intake SHALL reject automatic admission when the project is administratively active but `execution_policy.is_executor` is false. It SHALL continue to use GitHub eligibility and strict per-project FIFO and SHALL not create a local backlog to compensate.

#### Scenario: Active manual-only project is not admitted
- **GIVEN** a project is ACTIVE and `is_executor=false`
- **WHEN** automatic intake attempts admission
- **THEN** no issue is admitted
- **AND** the project remains available only to its existing manual controls
