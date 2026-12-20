## ADDED Requirements

### Requirement: Initial implementation E2E stays scoped to Change-requested behavior
During `APPLY` and `VERIFY`, prompt instructions and automatic candidate test selection SHALL scope unit and browser E2E execution solely to the files and specs requested by the authorized Change, rather than running an entire repository E2E regression suite.

#### Scenario: APPLY and VERIFY prompts mandate Change-scoped E2E execution
- **WHEN** `NativeOrchestrationCoordinator` builds the native `APPLY` or `VERIFY` prompt
- **THEN** the prompt explicitly instructs the agent to run only the unit and E2E tests/specs corresponding to the Change and never a full-repository regression suite.

#### Scenario: CandidateTestResolver scopes Node test execution when Change test files are present
- **GIVEN** a Node/JS candidate worktree without explicit `project_checks` where `changed_paths` includes specific `tests/*.test.js` / `*.spec.*` files
- **WHEN** `CandidateTestResolver.resolve` builds the `APPLY` test plan
- **THEN** it selects a scoped `node --test` command targeting those changed test files instead of invoking the global `npm run test:e2e` suite.
