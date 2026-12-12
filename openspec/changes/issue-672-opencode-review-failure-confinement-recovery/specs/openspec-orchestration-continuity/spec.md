## ADDED Requirements

### Requirement: Actionable bounded recovery for independent code review provider failure

When an independent CODE_REVIEW attempt fails because of a provider error, the system SHALL expose an actionable recovery state tied to the failed attempt and candidate. It MUST use the existing single-use, run- and attempt-bound operator authorization for each retry, preserve the current candidate and review evidence, and pause again after any failed retry without automatically dispatching another. It MUST NOT leave the failure as an unexplained `PAUSED` state or advance the Run without an approved review result.

#### Scenario: Provider failure is visible and recoverable
- **GIVEN** a CODE_REVIEW attempt ends with `provider_error`
- **WHEN** the Run state is exposed to the operator
- **THEN** it identifies the provider failure and failed attempt and presents the existing authorized recovery action for the same candidate

#### Scenario: Recovery authorization is single-use and run-bound
- **GIVEN** the operator authorizes recovery for a failed CODE_REVIEW attempt
- **WHEN** mini me resumes the review
- **THEN** it resumes the same Run and candidate using that single-use authorization
- **AND** a later retry requires a new explicit operator authorization
- **AND** an invalid authorization MUST remain blocked for explicit human intervention

#### Scenario: Failed review does not advance the Run
- **GIVEN** a CODE_REVIEW attempt has a provider error or no authoritative verdict
- **WHEN** recovery is unavailable, rejected, or exhausted
- **THEN** mini me MUST preserve the failure details and MUST NOT advance the Run as if review were approved
