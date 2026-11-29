# Spec Delta

## ADDED Requirements

### Requirement: Proyectos exposes rotation state without inventing authority
Proyectos SHALL render the authoritative global rotation mode, project participation, active run and deferred transition fields when supplied by the existing API. It SHALL use existing mutation authority and SHALL display confirmed state after refresh or an error after rejection.

#### Scenario: Rotation header reflects confirmed mode
- **WHEN** the projects payload reports rotation ON or OFF
- **THEN** the single header switch reflects that value
- **AND** no per-card duplicate global switch is shown

#### Scenario: Mutation failure does not simulate success
- **WHEN** an existing project or mode mutation fails
- **THEN** the view retains the confirmed value and displays the error
