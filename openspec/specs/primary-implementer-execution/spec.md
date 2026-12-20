# Primary Implementer Execution Specification

## Purpose

Executes the configured primary implementer agent (Codex or Antigravity) in an isolated process with strict timeouts, environment controls, and secret redaction.

## Requirements

### Requirement: Primary implementer invocation
The system SHALL invoke the project's configured primary implementer agent as a child process inside the dedicated candidate worktree directory. The configured implementer CLI invocation SHALL be proven to run headless without interactive human approval, and its flags SHALL be validated against the installed CLI version before a full attempt is consumed.

#### Scenario: Configured implementer started
- **WHEN** an execution job enters the `RUNNING` status
- **THEN** the system SHALL launch the configured implementer agent CLI/subprocess within the candidate worktree root with appropriate prompt and task context.

#### Scenario: Unsupported or deprecated CLI flags fail preflight
- **WHEN** a configured implementer invocation uses flags unsupported or deprecated by the installed CLI version
- **THEN** preflight SHALL fail with a deterministic reason and SHALL NOT consume a full implementation attempt.

#### Scenario: Implementer runs headless without human interaction
- **WHEN** the configured implementer invocation is executed
- **THEN** it SHALL complete without requiring interactive human approval, and non-interactive approval behavior SHALL be proven against the installed CLI.

### Requirement: Execution timeout and process control
The system SHALL enforce a configurable execution timeout for the implementer process, terminating any stalled process cleanly and leaving no orphan subprocesses on cancellation.

#### Scenario: Implementer execution exceeds timeout
- **WHEN** the implementer subprocess runs longer than the configured timeout duration
- **THEN** the system SHALL terminate the subprocess group (SIGTERM followed by SIGKILL), update the job status to `FAILED`, and record a `JOB_TIMEOUT` event.

#### Scenario: Implementer cancellation leaves no orphan processes
- **WHEN** an implementer execution is cancelled or interrupted
- **THEN** the system SHALL terminate the subprocess group (SIGTERM followed by SIGKILL after a bounded grace period) and SHALL NOT leave orphan subprocesses running.

### Requirement: Implementer log capture and secret redaction
The system SHALL capture stdout and stderr from the implementer process, redact all sensitive patterns, and persist them in the job execution log.

#### Scenario: Redacted output persisted to job logs
- **WHEN** the implementer produces console output containing API keys or database connection passwords
- **THEN** all secret patterns are replaced with `[REDACTED]` before lines are saved to `job_logs` or emitted via API/CLI.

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
