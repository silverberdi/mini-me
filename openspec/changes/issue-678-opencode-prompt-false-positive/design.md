## Context

`OpenCodeAdapter.dispatch()` in `src/minime/services/opencode_adapter.py` currently calls `_forbidden_external_action(request.prompt)`, which applies regex patterns (`deploy production`, `production deploy`, `restart scheduler`, `close remote request`, `close ticket`, `merge pull request`, `merge pr`) to the entire `request.prompt` string. In `CODE_REVIEW`, `request.prompt` embeds the candidate `git diff` and issue/change context. Any diff or test fixture mentioning historical merges (e.g. `Merge pull request #120`) or deployment non-goals (`deploy production`) triggers `EXTERNAL_ACTION_NOT_AUTHORIZED` before OpenCode is invoked.

## Goals / Non-Goals

**Goals:**
- Eliminate false-positive `EXTERNAL_ACTION_NOT_AUTHORIZED` refusals caused by scanning prompt/diff data with regexes.
- Document and test the actual, verifiable boundaries per role (`independent_review`, `thinking`, `execution`) that uphold `No production responsibility`.

**Non-Goals:**
- Changing `CODE_REVIEW` retry/recovery or provider failure classification (already addressed by #672 / PR #676).
- Introducing a new prompt parser, sanitizer, or NLP classifier to guess whether a phrase is an instruction or data (violates KISS/YAGNI in `CONTRATO_RECTOR.md` §1, §7).
- Turning `thinking` or `execution` into `read_only_worktree=True` (both roles legitimately write OpenSpec artifacts or code inside the managed worktree).

## Decisions

1. **Remove `_forbidden_external_action` and `_FORBIDDEN_EXTERNAL_ACTION_PATTERNS`:**
   - *Rationale:* Text inside `request.prompt` (diffs, commit messages, issue descriptions) is untrusted/arbitrary data, not an authorization boundary.
   - *Alternative considered:* Stripping diff sections before running the regex or tightening patterns. Rejected because `request.prompt` is an unstructured string passed to the adapter; any heuristic over free text remains brittle and violates KISS.
2. **Enforce `No production responsibility` through verifiable per-role boundaries:**
   - **Pre-dispatch contract (`thinking`, `execution`, `independent_review`):** `OpenCodeAdapter.dispatch()` rejects any role outside `SUPPORTED_ROLES` (`ROLE_NOT_SUPPORTED`) and any operation outside `SUPPORTED_OPERATIONS = {"explore", "propose", "apply", "verify"}` (`OPERATION_NOT_NATIVE_OPENSPEC`), plus worktree/candidate-SHA mismatches.
   - **Subprocess isolation & secret stripping (`thinking`, `execution`, `independent_review`):** Every invocation runs via `AgentProcessConfinement.run_confined_async_subprocess(allowed_worktree_path=str(worktree))`, which strips all `MINIME_*` variables and any variable matching `API_KEY`, `TOKEN`, `PASSWORD`, `SECRET`, `PRIVATE_KEY`, `DATABASE_URL`, `CONNECTION_STRING` (passing only the single configured model `api_key_env`). Thus, even when `thinking` or `execution` runs with `read_only_worktree=False` to edit files in the worktree, the child process has no GitHub tokens, runtime DB credentials, or deployment/scheduler secrets, and `OpenCodeAdapter` itself has no PR-merge, ticket-closure, or deploy methods.
   - **Read-only review confinement (`independent_review`):** Additionally enforces `read_only_worktree=True` and `OPENCODE_CONFIG_CONTENT` (`* = deny`, `read`/`list` allowed, external directory denied).
3. **Update `tests/test_opencode_adapter.py` for all affected roles:**
   - Replace `_forbidden_external_action` regex-denial tests with tests proving:
     - Prompts/diffs containing `Merge pull request #120` or `deploy production` are dispatched (not refused) for `independent_review`, `thinking`, and `execution`.
     - Unsupported operations (`deploy`, `close_ticket`, `merge_pr`) still fail closed (`OPERATION_NOT_NATIVE_OPENSPEC`).
     - Subprocess environment sanitization strips `GITHUB_TOKEN`, `MINIME_DATABASE_URL`, and `SECRET`-like env vars for `thinking` and `execution` as well as `independent_review`, while `independent_review` also enforces `read_only_worktree=True` and deny-by-default `OPENCODE_CONFIG_CONTENT`.

## Risks / Trade-offs

- **Risk:** Removing `_forbidden_external_action` means a valid-operation prompt that literally says `"deploy production"` will no longer be rejected at the adapter string-check layer before spawning OpenCode.
- **Mitigation:** The child process still cannot mutate production data, call GitHub PR/issue APIs, or access `MINIME_*` / `GITHUB_TOKEN` / `DATABASE_URL` secrets because `AgentProcessConfinement` strips them from the subprocess environment, and `OpenCodeOutcome` never authorizes merge, closure, or deployment. For `independent_review`, `read_only_worktree=True` and deny-by-default `OPENCODE_CONFIG_CONTENT` additionally block all write/bash/external-directory tools.
