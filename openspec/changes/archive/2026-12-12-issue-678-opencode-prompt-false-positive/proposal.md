## Why

During real `CODE_REVIEW` runs (such as `Pilopia/multiplo` Issue #81, Run `e3633480-d0a5-46a7-91cc-22cb1d96a8f8`), `opencode_adapter.dispatch()` rejected the review before launching OpenCode with `EXTERNAL_ACTION_NOT_AUTHORIZED` because `_forbidden_external_action(request.prompt)` scans the entire prompt text—including the embedded `git diff` and issue context—for phrases such as `merge pull request`, `merge pr`, `deploy production`, or `close ticket`. Under `docs/CONTRATO_RECTOR.md` (v2.1 §1, §2, §7), prompt-text regexes are a brittle heuristic over candidate data rather than a real security boundary.

## What Changes

- Remove `_forbidden_external_action` and `_FORBIDDEN_EXTERNAL_ACTION_PATTERNS` from `opencode_adapter.py` so candidate diffs, commit references, or issue text mentioning historical merges or deployments no longer trigger false-positive `EXTERNAL_ACTION_NOT_AUTHORIZED` refusals across `thinking`, `execution`, and `independent_review`.
- Align `No production responsibility` with the verifiable boundaries that actually enforce it in `opencode_adapter.py` and `agent_confinement.py`:
  - **All roles (`thinking`, `execution`, `independent_review`):** strict `SUPPORTED_ROLES` / `SUPPORTED_OPERATIONS` contract checks (`explore`, `propose`, `apply`, `verify`), worktree/candidate-SHA binding, `AgentProcessConfinement` worktree isolation with sanitized subprocess environment (stripping `MINIME_*` and `TOKEN`/`SECRET`/`PASSWORD`/`PRIVATE_KEY`/`DATABASE_URL` variables, passing only the single configured `api_key_env`), and non-authoritative `OpenCodeOutcome` (the adapter never merges PRs, closes tickets, restarts the scheduler, or deploys).
  - **`independent_review` specifically:** additionally enforced `read_only_worktree=True` and deny-by-default `OPENCODE_CONFIG_CONTENT` (`* = deny`, `read`/`list` allowed, external directories denied).
- Update `tests/test_opencode_adapter.py` to replace prompt-regex denial assertions with tests proving that:
  1. Prompts/diffs containing phrases like `Merge pull request #120` or `deploy production` are not falsely refused across `independent_review`, `thinking`, and `execution`.
  2. Verifiable safety boundaries hold per role: unsupported operations/roles fail closed (`OPERATION_NOT_NATIVE_OPENSPEC`, `ROLE_NOT_SUPPORTED`), `AgentProcessConfinement` strips `MINIME_*` and secret/token env vars for all roles, and `independent_review` enforces `read_only_worktree=True` + deny-by-default permissions.

## Capabilities

### New Capabilities

### Modified Capabilities
- `opencode-cli-adapter`: Clarify that `No production responsibility` is enforced by role/operation contracts, sanitized confined subprocesses (`AgentProcessConfinement`), non-authoritative outcomes, and read-only permissions for `independent_review`—never by heuristic regex matching against prompt/diff text.

## Impact

- Code: `src/minime/services/opencode_adapter.py`.
- Tests: `tests/test_opencode_adapter.py`.
- No database migrations, API schema changes, UI changes, or production deployment required.
