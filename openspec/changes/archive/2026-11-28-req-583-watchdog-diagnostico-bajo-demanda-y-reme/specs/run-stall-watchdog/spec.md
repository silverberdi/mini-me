# Spec Delta

## MODIFIED Requirements

### Requirement: Global Watchdog configuration
The system SHALL expose a global Watchdog/SRE configuration in provider/model administration with a provider/model chosen from the currently registered catalog, a positive inactivity threshold defaulting to 3 minutes, and an operating mode of `Solo diagnóstico` or `Auto-remediación mecánica`. It SHALL persist these settings in PostgreSQL without persisting provider credentials, apply them across projects, and reject invalid or unavailable selections without silently substituting another provider.

#### Scenario: Save global Watchdog settings
- **WHEN** an authorized operator saves a catalog-backed provider/model, a positive inactivity threshold, and an operating mode
- **THEN** the API persists and returns those values as the authoritative global configuration
- **AND** every project uses the same saved settings

#### Scenario: Invalid or unavailable model selection
- **WHEN** a provider/model selection is absent from or unavailable in the registered catalog
- **THEN** the system reports the configuration problem
- **AND** retains the last valid configuration without selecting a fallback or incurring unconfigured spend

#### Scenario: Watchdog model unavailable at runtime
- **WHEN** a stalled run requires diagnosis but its configured Watchdog model is unavailable
- **THEN** the system still evaluates eligible deterministic mechanical playbooks
- **AND** it escalates any cause that cannot be established mechanically through the existing human-gate authority
- **AND** it does not block unrelated runs

## ADDED Requirements

### Requirement: Forced on-demand diagnosis
The Watchdog SHALL accept an explicitly authorized on-demand diagnosis for an identified project and Run, evaluate current process, activity, stage, recovery-hold, pause, candidate, and gate evidence immediately, and bypass the passive inactivity threshold when `force=True` or `threshold_minutes=0`. A forced diagnosis SHALL return a structured result identifying whether mechanical recovery was accepted, is not eligible, or requires human intervention; it SHALL not fabricate a stall or mutate state merely because the request was forced.

#### Scenario: Forced diagnosis bypasses passive threshold
- **WHEN** an authorized operator requests diagnosis with `force=True` for a Run whose last activity is newer than the passive threshold
- **THEN** the service inspects the Run immediately
- **AND** it returns the current diagnosis without waiting for the passive threshold

#### Scenario: Orphaned or dead process is inspected in real time
- **WHEN** the recorded process identity is `GONE` or has no output activity during execution
- **THEN** the forced diagnosis evaluates current process and Run evidence
- **AND** the response identifies whether the state is mechanically recoverable or requires human intervention

#### Scenario: Paused recovery hold is inspected in real time
- **WHEN** a Run is `PAUSED` or has a pending `recovery_hold` after an early-stage failure
- **THEN** the forced diagnosis evaluates the current persisted stage, candidate, gate, and recovery evidence
- **AND** it does not wait for the passive observer to classify the Run

#### Scenario: Non-recoverable review rejection does not synthesize retry
- **WHEN** the current evidence identifies a substantive code-review rejection or an irresolvable conflict
- **THEN** the response states the exact human decision required
- **AND** no synthetic `RETRY` action is emitted

### Requirement: On-demand mechanical remediation authorization
When the configured mode is `mechanical_remediation` and deterministic evidence proves a recoverable mechanical failure, the Watchdog SHALL obtain a transactional authorization for one idempotent retry bound to the same project, Run, stage, and candidate, using actor `system:watchdog_ondemand`, and SHALL notify the existing scheduler wake-up path. It SHALL fail closed for ambiguous evidence, substantive review rejection, stale identity, or a prior exhausted attempt.

#### Scenario: Recoverable on-demand remediation is accepted
- **WHEN** a forced diagnosis proves a recoverable mechanical failure and the mode is `mechanical_remediation`
- **THEN** the system records one `OperatorActionRecord` of type `RETRY` with state `ACCEPTED` and actor `system:watchdog_ondemand`
- **AND** it notifies the scheduler through `notify_scheduler_wakeup`
- **AND** the scheduler re-evaluates the same Run in its next cycle

#### Scenario: Diagnostic-only mode does not mutate
- **WHEN** a forced diagnosis finds a mechanically recoverable failure while the mode is diagnostic-only
- **THEN** the system returns the recovery eligibility and required operator action
- **AND** it emits no accepted retry and performs no lifecycle mutation

#### Scenario: Repeated request is idempotent
- **WHEN** the same forced request is delivered again for the same Run, stage, candidate, and diagnosis identity
- **THEN** the system returns the prior action result
- **AND** it does not create a duplicate retry or scheduler wake-up effect

### Requirement: Passive threshold default migration
The canonical persisted and application fallback value for `inactivity_threshold_minutes` SHALL be 3, and the change SHALL version that default through the PostgreSQL migration path. An explicitly configured passive value, including 15 minutes, SHALL remain honored; only an explicit forced diagnosis bypasses the passive threshold.

#### Scenario: New configuration uses the reduced default
- **WHEN** Watchdog configuration is created without an explicit inactivity threshold
- **THEN** the returned and persisted threshold is 3 minutes
- **AND** the model, repository fallback, and migration agree on that value

#### Scenario: Explicit passive threshold remains effective
- **WHEN** an operator or existing configuration explicitly sets a passive threshold of 15 minutes
- **THEN** passive observation uses 15 minutes
- **AND** a non-forced observation does not diagnose a progressing Run merely because the default changed
