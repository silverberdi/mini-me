# Spec Delta

## ADDED Requirements

### Requirement: Execution policy supports explicit multi-project participation
Project execution policy SHALL preserve independent `is_executor` authorization for multiple projects and SHALL expose the persisted global rotation mode through the existing operational configuration contract. A mode change SHALL not alter immutable identity, onboarding status, or administrative lifecycle.

#### Scenario: Authorizing one project does not disable another
- **GIVEN** two prepared projects are authorized participants
- **WHEN** the operator changes one project's participation control
- **THEN** the other project's authorization remains unchanged
- **AND** both values are returned from the authoritative project payload

#### Scenario: First installation defaults rotation OFF
- **WHEN** the capability is installed or upgraded for an existing installation
- **THEN** global rotation is OFF
- **AND** no additional project is enabled or reactivated by inference
