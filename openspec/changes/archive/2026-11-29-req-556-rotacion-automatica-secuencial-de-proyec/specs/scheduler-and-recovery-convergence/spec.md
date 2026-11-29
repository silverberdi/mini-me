# Spec Delta

## ADDED Requirements

### Requirement: Fresh admission uses the central project selector
Fresh admission after a completed or recovered run SHALL be requested through the existing scheduler/coordinator path and SHALL use the authorized circular project selector. The coordinator SHALL NOT directly admit the next FIFO issue for the same project as a completion side effect.

#### Scenario: Run completion returns control to the wheel
- **GIVEN** a run completes its implementation, documentation, and remote closure
- **WHEN** deferred transitions are applied and the run is finalized
- **THEN** the coordinator finishes the run before requesting another admission
- **AND** the next project is selected by the central scheduler
