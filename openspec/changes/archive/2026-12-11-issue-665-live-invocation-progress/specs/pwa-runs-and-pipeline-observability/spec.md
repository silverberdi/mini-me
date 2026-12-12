## ADDED Requirements

### Requirement: Trabajo actual shows live stage invocation progress
For the selected project and Run, the supervision response SHALL expose the currently active stage invocation only when durable invocation-start evidence has no matching terminal event and the Run is active without a pending human gate. The response SHALL include the invocation stage, actual execution role/provider/model when observed, and its persisted start timestamp. The response SHALL expose the latest persisted worktree recovery or remediation event for context without treating that historical event as an active invocation. Trabajo actual SHALL display the active role/provider/model and SHALL update elapsed time from the persisted start timestamp using the client clock; it SHALL NOT infer progress, percentage, provider/model identity, or activity from the current stage alone. If identity or start evidence is unavailable, the UI SHALL label it as unavailable. When there is no active invocation, including a pending human gate or terminal Run, the UI SHALL NOT display a running agent or active elapsed timer.

#### Scenario: Active invocation shows observed identity and elapsed time
- **GIVEN** the selected Run is active and has a durable invocation-start event without a matching terminal event or pending human gate
- **WHEN** the operator views Trabajo actual
- **THEN** the supervision response identifies the active stage and its actual role/provider/model when observed
- **AND** the view displays the persisted invocation start time and elapsed time calculated from it
- **AND** elapsed time advances in the client without fabricating a percentage or progress estimate

#### Scenario: Recent worktree recovery remains visible as history
- **GIVEN** the selected Run has a persisted worktree recovery or remediation event
- **WHEN** the operator views Trabajo actual
- **THEN** the view presents the latest relevant event and its observed time and result
- **AND** it distinguishes that event from the currently active invocation

#### Scenario: Human gate or terminal Run has no fictitious activity
- **GIVEN** the selected Run has a pending human gate, is terminal, or has no unmatched invocation-start event
- **WHEN** the operator views Trabajo actual
- **THEN** the view does not show an agent as currently running or an active invocation timer
- **AND** it preserves any observed worktree recovery event as historical context

#### Scenario: Missing invocation identity stays explicit
- **GIVEN** an active invocation has a persisted start timestamp but its role, provider, or model was not observed
- **WHEN** the operator views its progress
- **THEN** Trabajo actual labels the unavailable identity field as unavailable
- **AND** it does not infer that field from a project default, a previous invocation, or the Run stage

#### Scenario: Supervision remains scoped to the requested Run
- **GIVEN** an authenticated operator requests supervision for a project and Run
- **WHEN** the API builds live invocation and recovery data
- **THEN** every projected event belongs to that exact Run and project
- **AND** no invocation data from another Run is exposed
