## ADDED Requirements

### Requirement: Global Pipeline Progress Bar and Non-OpenSpec Intra-Stage Bar in Trabajo Actual
In Trabajo Actual, the system SHALL render a global pipeline progress bar in place of the individual stage card grid, while preserving the current stage/status indicator and the stage illustration. When the active or selected Run is in a non-OpenSpec stage with real observable check or test evidence (`RUNNING_TESTS`, `RUNNING_CHECKS`, `PR1_PENDING`, `POST_PR1_E2E_PENDING`), the system SHALL render a second reactive progress bar reflecting only observed check/test progress without adding schedulers or fabricated percentages. When the Run is in any native OpenSpec stage (`EXPLORING`, `PROPOSING`, `VALIDATING`, `IMPLEMENTING`, `VERIFYING`, `DOC_CLOSING`), the system SHALL NOT render the intra-stage progress bar.

#### Scenario: Global progress bar preserves stage label and illustration
- **WHEN** Trabajo Actual renders a Run with a known orchestration stage
- **THEN** it displays a global pipeline progress bar instead of the stage card grid
- **AND** preserves the current stage status indicator and stage illustration.

#### Scenario: Reactive second bar shown only in observable non-OpenSpec stages
- **WHEN** a Run is in `PR1_PENDING` with `required_project_ci_checks` or in `POST_PR1_E2E_PENDING` with `post_pr1_e2e_evidence` (or `RUNNING_TESTS` / `RUNNING_CHECKS` with observed checks)
- **THEN** Trabajo Actual renders the second progress bar reflecting the observed check state/completion without polling loops or fabricated percentages.

#### Scenario: No intra-stage bar rendered during native OpenSpec stages
- **WHEN** a Run is in `EXPLORING`, `PROPOSING`, `VALIDATING`, `IMPLEMENTING`, `VERIFYING`, or `DOC_CLOSING`
- **THEN** Trabajo Actual renders only the global progress bar and omits the intra-stage bar.
