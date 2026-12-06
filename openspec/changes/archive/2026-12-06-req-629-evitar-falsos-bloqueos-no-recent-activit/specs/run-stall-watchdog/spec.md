# Spec Delta

## MODIFIED Requirements

### Requirement: Detect inactivity without perturbing progressing runs

The Watchdog SHALL use the existing scheduler/reconciliation cycle and durable stage/activity evidence to detect an active run whose stage has had no new stage event or observable activity for longer than the configured threshold, or whose recorded child process is proven absent while its claim remains. A normalization invocation represented by the existing stage-invocation evidence SHALL be evaluated using its recorded `attempt_id` and `process_identity`: `ALIVE` SHALL be treated as observable progress, `GONE` SHALL prove absence for that invocation, and `UNKNOWN` SHALL remain unproven. A run with a live recorded child process, or during the initial transition before process absence is proven, SHALL not be classified as `no_recent_activity`. A run with current observable progress SHALL incur no Watchdog model call, remediation, lifecycle mutation, or added wait. Detection SHALL identify project, run, stage, and candidate identity from authoritative persisted state.

#### Scenario: Healthy run continues to progress

- **WHEN** an active run emits new stage events or other existing observable activity within the configured threshold
- **THEN** the Watchdog performs no diagnosis or mutation for that run
- **AND** normal orchestration proceeds through its existing authority

#### Scenario: Inactivity threshold is exceeded

- **WHEN** an active run has no stage event or observable activity beyond the configured threshold
- **THEN** the Watchdog records the observed inactivity and starts at most one diagnosis for that run, stage, and candidate identity
- **AND** it does not create a new pipeline stage or competing scheduler

#### Scenario: Child process is proven absent while claim remains

- **WHEN** process evidence proves that the recorded stage child process has ended but its durable claim remains active
- **THEN** the Watchdog classifies the run for canonical recovery immediately without waiting for the inactivity threshold
- **AND** it preserves the claim and candidate until the canonical recovery authority evaluates them

#### Scenario: Live normalization is not a false no-recent-activity stall

- **WHEN** pre-Explore normalization has exceeded the configured inactivity threshold
- **AND** its durable invocation records a live child process with `child_process_state = ALIVE`
- **THEN** the Watchdog SHALL observe the live process
- **AND** SHALL not emit `no_recent_activity` or initiate recovery for that invocation

#### Scenario: Initial normalization transition fails closed

- **WHEN** pre-Explore normalization has started but its recorded child process is absent, unavailable, or not yet proven gone
- **THEN** the Watchdog SHALL distinguish the transition from a genuinely orphaned Run
- **AND** SHALL not emit `no_recent_activity` solely because the Run is still in its initial transition
- **AND** it SHALL preserve the evidence for a later observation through the existing recovery authority

#### Scenario: Finished normalization is proven gone

- **WHEN** a normalization invocation has a recorded process identity and process inspection proves that identity is gone
- **THEN** the Watchdog SHALL observe `child_process_state = GONE`
- **AND** it SHALL make the process absence available to the existing orphan/recovery classification without inventing a new state
