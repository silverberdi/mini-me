# opencode-cli-adapter Specification

## MODIFIED Requirements

### Requirement: Candidate evidence is immutable and attributable

Every authorized invocation MUST record the provider/CLI identity, role, project, worktree, input operation, observable tool result, artifacts, and outcome against the candidate SHA or an explicitly recorded immutable candidate identity, including extracted token metrics and observed invocation cost.

#### Scenario: Successful tool result is attributable
- **WHEN** OpenCode reads or edits files or runs a linter/test
- **THEN** the invocation and its observable result MUST be linked to the candidate identity, including the affected artifact or command outcome

#### Scenario: Evidence cannot be attached to an unknown candidate
- **WHEN** a result lacks a verified candidate SHA or durable candidate identity
- **THEN** mini me MUST reject it as authoritative evidence and MUST NOT advance the lifecycle

#### Scenario: Observed tokens and cost are extracted from OpenCode execution
- **WHEN** an OpenCode CLI invocation completes successfully
- **THEN** the adapter extracts input, output, and total token usage, session identifiers, and observed monetary cost from the CLI execution output or provider payload
