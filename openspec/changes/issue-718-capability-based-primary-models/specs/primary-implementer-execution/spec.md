## ADDED Requirements

### Requirement: Capability-verified native OpenSpec Apply
The system SHALL dispatch native OpenSpec Apply through a configured execution integration only when that integration has verified file-editing and required tool capabilities for the stage. OpenCode SHALL be eligible when those capabilities, authorization, bounded capacity, health, and budget are verified. Every eligible invocation SHALL retain managed worktree isolation and tool controls; catalog presence alone SHALL NOT establish execution capability.

#### Scenario: OpenCode completes the authorized Apply stage
- **GIVEN** an authorized OpenCode model has verified editing and required tool capabilities, and its capacity and budget are eligible
- **WHEN** native OpenSpec Apply is dispatched for an isolated candidate
- **THEN** it can read and modify only the managed candidate under configured tool controls and returns an observable native workflow result

#### Scenario: OpenCode lacks required tools
- **GIVEN** OpenCode can answer through an API but cannot perform the required file and tool operations
- **WHEN** Apply eligibility is checked
- **THEN** Apply is rejected before invocation with the missing capability identified

#### Scenario: Worktree confinement is unavailable
- **GIVEN** a stage-capable integration is configured but candidate isolation or tool controls cannot be verified
- **WHEN** Apply is prepared
- **THEN** the system refuses dispatch and preserves the candidate without invoking the agent
