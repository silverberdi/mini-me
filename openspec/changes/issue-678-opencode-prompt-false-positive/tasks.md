## 1. Remove prompt-regex external action heuristic

- [x] 1.1 Remove `_FORBIDDEN_EXTERNAL_ACTION_PATTERNS`, `_forbidden_external_action()`, and its `EXTERNAL_ACTION_NOT_AUTHORIZED` guard in `src/minime/services/opencode_adapter.py`, verifying no other callers or consumers remain in `src/`.
- [x] 1.2 Verify `OpenCodeAdapter.dispatch()` enforces `SUPPORTED_ROLES`, `SUPPORTED_OPERATIONS`, `AgentProcessConfinement` environment sanitization (`MINIME_*` and secret/token stripping) for `thinking`, `execution`, and `independent_review`, plus `read_only_worktree=True` and `OPENCODE_CONFIG_CONTENT` for `independent_review`.

## 2. Update focused tests and verify

- [x] 2.1 Remove obsolete `_forbidden_external_action` / `EXTERNAL_ACTION_NOT_AUTHORIZED` regex tests in `tests/test_opencode_adapter.py` and add focused tests proving:
  - prompts/diffs containing `Merge pull request #120` or `deploy production` are dispatched (not refused) across `independent_review`, `thinking`, and `execution`;
  - unsupported operations (`deploy`, `close_ticket`, `merge_pr`) fail closed with `OPERATION_NOT_NATIVE_OPENSPEC`;
  - `AgentProcessConfinement` strips `GITHUB_TOKEN` / `MINIME_*` / secret env vars for `thinking` and `execution` (with `read_only_worktree=False`), while `independent_review` enforces `read_only_worktree=True` and deny-by-default permissions.
- [x] 2.2 Run focused verification (`pytest tests/test_opencode_adapter.py`) and record observable command output.
