## MODIFIED Requirements

### Requirement: Proven pre-dispatch capacity failure is retryable

When the selected provider rejects capacity before its CLI is invoked, the system SHALL close the native stage invocation and dispatch action as a failed preflight with explicit evidence that no external invocation was started, SHALL release the durable claims, and SHALL preserve the Run-bound recovery path. It SHALL NOT classify that proven pre-dispatch refusal as an ambiguous external effect. Failures after invocation begins remain subject to the existing ambiguous-effect rules.

#### Scenario: Capacity refusal before CLI invocation

- **GIVEN** a Run-bound stage dispatch has been durably admitted
- **WHEN** provider capacity preflight rejects the stage before the CLI process starts
- **THEN** the stage invocation and dispatch action are durably closed as failed with `preflight_failure_proven`
- **AND** both claims are released
- **AND** a later native recovery authorization can retry the same Run/candidate without an observe-before-repeat block
- **AND** no CLI invocation is emitted by the failed attempt
