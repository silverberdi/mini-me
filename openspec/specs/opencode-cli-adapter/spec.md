# opencode-cli-adapter Specification

## Purpose

Define a controlled, provider-neutral OpenCode CLI adapter that lets mini me delegate approved agent work in an isolated project worktree while preserving native OpenSpec lifecycle authority, repository identity, evidence integrity, and fail-closed provider policy.

## Requirements

### Requirement: Disabled-by-default OpenCode invocation

The system MUST keep the F9 OpenCode adapter disabled until an explicit operator authorization enables it for a configured project and role. A disabled adapter MUST NOT invoke OpenCode, a model API, a scheduler, a remote ticket mutation, or a deployment.

#### Scenario: Disabled F9 refuses dispatch
- **WHEN** mini me receives an execution or independent-review request while F9 remains disabled or lacks project-role authorization
- **THEN** it MUST refuse dispatch before starting OpenCode and MUST record a non-mutating reason that the capability is not authorized

#### Scenario: Explicit authorization enables only the selected scope
- **WHEN** an operator authorizes OpenCode for one configured project and one supported role
- **THEN** the adapter MUST accept only that project-role scope and MUST leave all other projects and roles disabled

### Requirement: Isolated CLI execution in the managed worktree

An authorized OpenCode invocation MUST run in the exact managed execution or review worktree bound to the candidate and MUST NOT mutate the runtime checkout, main workspace, another project, or an unbound path.

#### Scenario: Implementer invocation is isolated
- **WHEN** an authorized `execution` request is dispatched for a candidate with a verified repository, base commit, and worktree identity
- **THEN** OpenCode MUST start in that worktree and all file/tool effects MUST be confined to its authorized boundary

#### Scenario: Binding or candidate mismatch fails closed
- **WHEN** repository, worktree, branch, candidate SHA, or ownership evidence is missing, stale, or contradictory
- **THEN** mini me MUST refuse the OpenCode invocation without filesystem mutation and MUST preserve the mismatch evidence

### Requirement: Native tool and OpenSpec boundary

The adapter MUST expose only the host CLI capabilities that OpenCode natively provides and MUST invoke the installed official OpenSpec workflows without reimplementing prompts, artifact generation, shell execution, semantic verification, sync, or archive behavior in mini me.

#### Scenario: Official workflow remains authoritative
- **WHEN** an authorized OpenCode agent performs `explore`, `propose`, `apply`, or `verify`
- **THEN** the corresponding installed OpenSpec workflow MUST remain the authority for its artifacts and lifecycle result

#### Scenario: No parallel workflow is created
- **WHEN** OpenCode is configured for a project
- **THEN** the system MUST NOT create a parallel queue, scheduler, OpenSpec generator, prompt substitute, semantic verifier, or archive/merge implementation

### Requirement: Role separation and review independence

The adapter MUST support configured `thinking`, `execution`, and `independent_review` roles while preserving read-only review constraints and denying merge, approval, ticket closure, lifecycle, and deployment authority to OpenCode.

#### Scenario: Thinking role is authorized for OpenCode
- **WHEN** an authorized `thinking` request is dispatched to OpenCode
- **THEN** OpenCode is invoked with the corresponding thinking operation (explore or propose) in the managed worktree without refusing the role

#### Scenario: Reviewer is read-only and independent
- **WHEN** OpenCode is dispatched as `independent_review`
- **THEN** it MUST receive the immutable candidate identity and permitted review inputs, MUST NOT mutate the candidate, and MUST be different from the candidate author under the project review policy

#### Scenario: OpenCode cannot self-approve or merge
- **WHEN** an OpenCode invocation produces a result for any supported role
- **THEN** the result MUST NOT authorize merge, approval, remote ticket closure, deployment, or a lifecycle transition reserved for mini me or the operator

### Requirement: Candidate evidence is immutable and attributable

Every authorized invocation MUST record the provider/CLI identity, role, project, worktree, input operation, observable tool result, artifacts, and outcome against the candidate SHA or an explicitly recorded immutable candidate identity, including extracted token metrics and observed invocation cost.

#### Scenario: Successful tool result is attributable
- **WHEN** OpenCode reads or edits files or runs a linter/test
- **THEN** the invocation and its observable result MUST be linked to the candidate identity, including the affected artifact or command outcome

#### Scenario: Evidence cannot be attached to an unknown candidate
- **WHEN** a result lacks a verified candidate SHA or durable candidate identity
- **THEN** mini me MUST reject it as authoritative evidence and MUST NOT advance the lifecycle

#### Scenario: Observed tokens and cost are extracted from OpenCode execution
- **WHEN** an OpenCode CLI invocation completes successfully
- **THEN** the adapter extracts input, output, and total token usage, session identifiers, and observed monetary cost from the CLI execution output or provider payload

### Requirement: Provider failure is fail-closed

OpenCode adapter failures, including quota exhaustion, timeout, authentication failure, unavailable host CLI, malformed output, or OpenRouter/API errors, MUST terminate the current invocation safely and delegate recovery or fallback to the existing provider policy. Failure classification MUST distinguish provider quota or authentication failures from permission and tool denials using evidence tied to the failure cause; incidental status codes or provider terms elsewhere in stderr MUST NOT override a more specific denial classification.

#### Scenario: OpenRouter quota or timeout
- **WHEN** an OpenRouter-backed OpenCode call exhausts quota or times out
- **THEN** mini me MUST preserve the failure evidence, MUST avoid an unapproved retry or fallback spend, and MUST fail closed under the existing provider policy

#### Scenario: Partial tool failure
- **WHEN** a tool command fails or OpenCode exits with an incomplete or ambiguous result
- **THEN** the result MUST be non-authoritative until verified by the applicable official workflow and MUST NOT advance, merge, close, or deploy the candidate

#### Scenario: Permission denial contains incidental provider markers
- **GIVEN** OpenCode reports a permission or tool denial and its diagnostic output also contains an incidental `429`, `402`, `rate limit`, or `quota` string
- **WHEN** mini me classifies the failed invocation
- **THEN** it MUST preserve the permission or tool denial as the cause and MUST NOT classify the failure as provider quota or rate limit unless the failure evidence explicitly identifies that as its cause

#### Scenario: Strong quota and denial diagnostics conflict
- **GIVEN** a failed invocation contains a permission or tool denial and a separate diagnostic explicitly reports quota exhaustion or rate limiting
- **WHEN** mini me cannot determine which diagnostic caused the process failure
- **THEN** it MUST preserve the diagnostics and classify the result as a generic process failure rather than guessing quota or denial precedence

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
