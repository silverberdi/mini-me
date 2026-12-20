## ADDED Requirements

### Requirement: Propose rejects unscoped full-repository test suites in tasks.md
During `PROPOSE` (including `UPDATE` / `CONTINUE` of planning artifacts), the system SHALL instruct the thinker to scope `tasks.md` verification and E2E tasks strictly to the test files/specs relevant to the Change, and SHALL deterministically reject `tasks.md` entries that command unscoped repository-wide suites (such as `npm run test`, `npm test`, `npm run test:e2e`, or bare `pytest` without a target path/filter).

#### Scenario: Propose rejects tasks.md with global npm run test:e2e
- **GIVEN** a `tasks.md` generated during `PROPOSE` contains a task commanding `npm run test:e2e` or `npm run test` without scoping to the Change's spec files
- **WHEN** `PROPOSE` validates the resulting `tasks.md`
- **THEN** the validation rejects `tasks.md` with a specific scope-violation diagnostic
- **AND** does not advance the change to `READY TO APPLY` with an unscoped full-repository regression task.

#### Scenario: Propose accepts Change-scoped test and E2E commands
- **GIVEN** a `tasks.md` whose verification tasks target specific Change files (e.g., `node --test tests/request-254-official-footer-logo-e2e.test.js` or `pytest tests/test_pr1_conflict_recovery.py`)
- **WHEN** `PROPOSE` validates `tasks.md`
- **THEN** the task scope check passes.
