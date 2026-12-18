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

### Requirement: Real primary-model journey evidence
Completion of this change SHALL be supported by real provider-backed evidence from an isolated candidate for the complete authorized workflow, including Explore, planning, native Apply, Verify, required review, and an implementation PR that remains open and unmerged, for both M4 and a second compatible model. A correct rejection is negative coverage only and SHALL NOT substitute for either positive journey. The evidence SHALL identify the effective model at every stage, the candidate and PR head SHA, stage invocation/result/effects, capacity evidence and age, unchanged eligibility policy, and confirmed invocation cost or its explicit unavailability reason.

#### Scenario: M4 completes the real workflow to an unmerged PR
- **GIVEN** an authorized OpenCode/OpenRouter MiniMax M4 profile is configured for thinking and execution, a distinct authorized DeepSeek reviewer is configured, and fresh capacity plus budget controls are verified
- **WHEN** an isolated authorized candidate completes Explore, planning, Apply, Verify, required review, and normal PR preparation
- **THEN** an observable PR exists with an open, unmerged state and candidate SHA matching the recorded evidence
- **AND** every stage records its effective model, invocation, result, and effects, plus confirmed cost or the reason it could not be confirmed
- **AND** no evidence or state from the real #254 pilot is changed or reused

#### Scenario: Second model completes the real workflow to an unmerged PR
- **GIVEN** the same integration has a second compatible model with verified stage capability, fresh capacity, and authorized budget
- **WHEN** it completes Explore, planning, Apply, Verify, required review, and normal PR preparation in an isolated candidate
- **THEN** an observable PR exists with an open, unmerged state and matching candidate/PR-head SHA evidence
- **AND** each stage records its invocation, result, effects, canonical model attribution, and confirmed cost or explicit unavailability reason
- **AND** it uses the same eligibility policy as M4 without a code or model-name exception

#### Scenario: Rejection does not pass the positive journey criterion
- **GIVEN** all negative eligibility tests pass but no real M4 provider-backed candidate reaches an open, unmerged PR
- **WHEN** the change is assessed for completion
- **THEN** the positive journey requirement remains incomplete and the missing invocation, result, or effect evidence is reported
