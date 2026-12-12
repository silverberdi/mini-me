## MODIFIED Requirements

### Requirement: No production responsibility

The OpenCode adapter MUST NOT deploy production systems, change production data, restart the scheduler, or close remote requests as a consequence of an invocation. This boundary MUST be enforced by:
1. Refusing unsupported operations or roles before process dispatch (`SUPPORTED_OPERATIONS` and `SUPPORTED_ROLES`).
2. Running every dispatched role (`thinking`, `execution`, `independent_review`) inside `AgentProcessConfinement` bound to the managed worktree with a sanitized environment that strips `MINIME_*` and credential/secret variables (`TOKEN`, `SECRET`, `PASSWORD`, `PRIVATE_KEY`, `DATABASE_URL`), passing only the single configured model `api_key_env`.
3. Enforcing `read_only_worktree=True` and deny-by-default `OPENCODE_CONFIG_CONTENT` permissions on `independent_review`.
4. Treating all OpenCode outputs as non-authoritative for PR merge, remote ticket closure, scheduler control, or production deployment, rather than relying on heuristic keyword matching over prompt or candidate diff text.

#### Scenario: Deployment-like command is requested
- **WHEN** an OpenCode request specifies an unsupported operation outside native OpenSpec operations (`explore`, `propose`, `apply`, `verify`), OR when a valid-operation prompt contains deployment/merge/closure wording
- **THEN** unsupported operations MUST fail closed before process dispatch (`OPERATION_NOT_NATIVE_OPENSPEC`), and valid-operation invocations MUST run confined to the managed worktree with `MINIME_*` and secret/token environment variables stripped (plus `read_only_worktree=True` and deny-by-default permissions for `independent_review`) and MUST NOT authorize or execute PR merge, remote ticket closure, scheduler restart, or production deployment as an adapter consequence

#### Scenario: Candidate diff or prompt text mentioning historical merges or deployments is not falsely refused
- **WHEN** an authorized `independent_review`, `thinking`, or `execution` invocation includes candidate diff lines, commit messages, or issue context containing phrases such as `Merge pull request #120` or `deploy production`
- **THEN** the adapter MUST NOT refuse dispatch based on prompt-text regex matching and MUST execute under the role's configured worktree confinement and sanitized environment
