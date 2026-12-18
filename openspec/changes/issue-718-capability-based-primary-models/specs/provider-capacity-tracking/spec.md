## ADDED Requirements

### Requirement: Central fail-closed stage eligibility
Before claiming or dispatching a stage, the system SHALL evaluate the configured integration, effective model availability, stage capability, authorization, health, bounded capacity, and permitted budget through one eligibility decision. Unknown capacity SHALL NOT be treated as unlimited, provider balance SHALL NOT be treated as invocation capacity, and the system SHALL NOT invent a cost or silently substitute another model. The decision SHALL identify the failed condition.

#### Scenario: Authorized OpenRouter capacity is verified
- **GIVEN** an authorized OpenCode/OpenRouter integration has a verified M4 model, stage capability, health, bounded capacity, and sufficient permitted budget
- **WHEN** Explore or Apply is prepared for dispatch
- **THEN** the profile is eligible and the decision records the harness, billing provider, and effective model separately

#### Scenario: Capacity is unknown
- **GIVEN** a configured primary has unknown or stale bounded-capacity evidence
- **WHEN** its stage is evaluated
- **THEN** the stage is rejected before claim with an actionable capacity reason and no fallback model is selected implicitly

#### Scenario: Budget cannot be verified
- **GIVEN** the integration cannot establish that the requested invocation is within its authorized budget
- **WHEN** the stage is evaluated
- **THEN** it is rejected before dispatch and no balance or estimated amount is represented as confirmed invocation cost

### Requirement: Post-claim eligibility failure closure
If eligibility or provider validation fails after a stage invocation has been claimed, the system SHALL record a traceable terminal outcome and actionable reason, release the claim according to the invocation contract, and prevent an orphaned started attempt from pausing the project. It SHALL NOT dispatch a replacement model or resume the real #254 pilot.

#### Scenario: Provider becomes ineligible after claim
- **GIVEN** an invocation claim exists and its provider fails capacity or capability validation before dispatch
- **WHEN** the failure is handled
- **THEN** the attempt reaches a durable terminal outcome, the claim is released, and no provider invocation occurs

#### Scenario: Failure cannot be persisted
- **GIVEN** post-claim failure evidence cannot be durably recorded
- **WHEN** the coordinator handles the failure
- **THEN** it fails closed, preserves the claim state for explicit recovery, and reports that closure was not confirmed rather than silently pausing or advancing the project
