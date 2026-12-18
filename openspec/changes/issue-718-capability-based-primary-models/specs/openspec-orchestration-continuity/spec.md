## ADDED Requirements

### Requirement: Pre-claim stage eligibility and attempt continuity
The coordinator SHALL evaluate profile and stage eligibility before opening or claiming an invocation. If a profile changes or provider validation fails after claim, the coordinator SHALL durably close the attempt with its reason and release the claim according to the invocation contract. It SHALL NOT leave a `STARTED` attempt orphaned, silently switch models, skip a control, or pause the project solely because that failed attempt remains open.

#### Scenario: Incompatible profile is rejected before claim
- **GIVEN** a configured profile is no longer eligible for the requested stage
- **WHEN** the coordinator prepares the stage
- **THEN** it returns an actionable rejection without creating an invocation claim

#### Scenario: Provider fails after invocation starts
- **GIVEN** a stage attempt is claimed and provider validation then fails
- **WHEN** the coordinator records the failure
- **THEN** the attempt has a traceable terminal outcome, its claim is released, and no replacement model is invoked

#### Scenario: Recovery does not resume the real pilot
- **GIVEN** the real Múltiplo #254 attempt is paused outside this isolated implementation
- **WHEN** this capability is configured or tested
- **THEN** no action changes, resumes, or redispatches that attempt
