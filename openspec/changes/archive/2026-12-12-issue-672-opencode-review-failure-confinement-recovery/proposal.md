## Why

Issue #672 describes three failures in the independent OpenCode review path: incidental provider keywords can misclassify tool denials, the reviewer can request filesystem access outside its candidate, and provider errors can leave a Run silently paused. Together these make review evidence unreliable and recovery unclear.

## What Changes

- Classify provider quota and authentication failures from structured or contextual evidence so incidental `429`, `402`, or quota wording does not override a permission or tool denial.
- Enforce a genuinely read-only, candidate-confined OpenCode review invocation, including denial of external directory access.
- Surface CODE_REVIEW provider failures with an actionable, bounded recovery path using the existing run-bound human authorization flow; do not leave them as silent `PAUSED` states or retry indefinitely.

## Capabilities

### New Capabilities

### Modified Capabilities
- `opencode-cli-adapter`: Failure classification and reviewer filesystem confinement behavior change.
- `reviewer-execution-contract`: The independent reviewer must be confined to read-only candidate inputs and external path access must be denied.
- `openspec-orchestration-continuity`: CODE_REVIEW provider failures must expose bounded, authorized recovery rather than remain silently paused.

## Impact

Expected implementation areas are `src/minime/services/opencode_adapter.py`, `src/minime/services/agent_confinement.py`, CODE_REVIEW handling in `src/minime/services/orchestration_coordinator.py`, and focused tests in `tests/test_opencode_adapter.py` plus the relevant coordinator/recovery tests. No database migration or production deployment is implied.
