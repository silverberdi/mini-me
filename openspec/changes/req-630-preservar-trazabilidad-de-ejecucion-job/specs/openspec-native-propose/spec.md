# Spec Delta

## MODIFIED Requirements

### Requirement: Native OpenSpec Propose Execution
The system SHALL dynamically resolve the official OpenSpec Propose workflow for the configured thinking agent based on the workflow actually installed in the worktree and provider prompt transport. If the workflow is not installed or incompatible, the system SHALL block fail-closed, record the missing capability, and preserve the Request. After successful Explore and before invoking the thinking agent through `CliAgentRunner`, the coordinator SHALL inspect the canonical worktree for `openspec/changes/<change-name>/`; when that directory is absent, it SHALL execute the installed official OpenSpec CLI command `openspec new change <change-name>` using the configured schema, whose default SHALL be `spec-driven`. When the directory already exists, the coordinator SHALL not execute the initializer and SHALL not overwrite or modify its existing artifacts. After this preflight, the thinking agent SHALL be invoked through `CliAgentRunner` and SHALL execute the official OpenSpec Propose workflow against the initialized canonical tree, producing canonical change artifacts (`proposal.md`, `specs/`, `design.md`, `tasks.md`) under `openspec/changes/<change-name>/`. Completion SHALL be based on the subprocess result, native OpenSpec validation, and observable artifacts; a required agent-authored `MINIME_WORKFLOW_RESULT` token or exact Explore sentinel SHALL NOT be the sole completion authority. mini me SHALL NOT generate these artifacts using Python template mergers, Markdown writers, or ad-hoc templates. During recovery of an orphaned `PROPOSING` invocation whose `candidate_sha` is null, the coordinator SHALL observe the existing worktree and run the official strict `openspec validate` before dispatching a fresh planning turn; complete valid artifacts SHALL be reused and continued, while incomplete or invalid artifacts SHALL be preserved and resumed only through the existing native OpenSpec workflow.

#### Scenario: Canonical change artifacts produced by agent executing Propose workflow
- **GIVEN** successful Explore completion with observable execution evidence
- **WHEN** mini me invokes the resolved official Propose workflow
- **THEN** the agent process runs in the confined worktree, executes the native OpenSpec Propose workflow, produces the canonical change artifacts, and records observable tool execution evidence
- **AND** strict OpenSpec CLI validation remains required before the change advances.

#### Scenario: Missing or invalid Propose artifacts block advancement
- **GIVEN** a Propose invocation exits successfully but required artifacts are absent, inconsistent, or fail native OpenSpec validation
- **WHEN** mini me evaluates stage completion
- **THEN** it does not infer completion from narrative or a model-authored token
- **AND** it reports the actual missing/invalid evidence and routes correction through the existing native OpenSpec workflow.

#### Scenario: Simulation of Propose artifacts via Python string templates is prohibited
- **GIVEN** the Propose stage is active
- **WHEN** artifact generation is evaluated
- **THEN** mini me accepts only artifacts produced by the configured agent executing the official OpenSpec workflow and does not synthesize them with Python templates or file writers.

#### Scenario: Missing Change is initialized natively before Propose dispatch
- **GIVEN** an active Run transitions to `PROPOSING` and `openspec/changes/<change-name>/` does not exist in the candidate worktree
- **WHEN** the coordinator prepares the thinking-agent dispatch
- **THEN** it executes `openspec new change <change-name>` through the official CLI before invoking `agent_runner.run`
- **AND** the agent receives the canonical worktree after initialization.

#### Scenario: Configured schema is used for native initialization
- **GIVEN** the canonical Change directory is absent and the project configures an OpenSpec schema
- **WHEN** the coordinator initializes the Change
- **THEN** the official CLI invocation uses that configured schema, defaulting to `spec-driven` when no schema is configured.

#### Scenario: Existing Change initialization is idempotent
- **GIVEN** an active Run transitions to `PROPOSING` and `openspec/changes/<change-name>/` already exists
- **WHEN** the coordinator prepares the thinking-agent dispatch
- **THEN** it does not invoke `openspec new change`
- **AND** it preserves the existing Change artifacts without overwriting or modifying them during preflight.

#### Scenario: Agent receives the initialized canonical tree
- **GIVEN** the coordinator has initialized a missing Change through the official CLI
- **WHEN** the Propose agent receives the candidate worktree
- **THEN** `proposal.md`, `specs/`, `design.md`, `tasks.md`, and `.openspec.yaml` are present from the official scaffold
- **AND** the agent focuses on authoring technical content through the native Propose workflow.

#### Scenario: Propose preflight does not use ad-hoc artifact generation
- **GIVEN** the coordinator must initialize a missing Change
- **WHEN** initialization is performed
- **THEN** it delegates exclusively to the installed OpenSpec CLI
- **AND** it does not create Python generators, Markdown scripts, or unofficial templates.

#### Scenario: Native pre-scaffolding permits validation to advance
- **GIVEN** a Change directory was absent when `PROPOSING` began
- **WHEN** the coordinator initializes it natively, dispatches Propose, and runs the applicable focused orchestration and adapter tests
- **THEN** the tests observe one initializer invocation for the missing Change, zero initializer invocations for an existing Change, and successful progression to `VALIDATING` without a missing-directory failure.

#### Scenario: Valid artifacts are reused during orphaned PROPOSING recovery
- **GIVEN** an orphaned invocation is in `PROPOSING` with `candidate_sha = null` and the existing worktree contains complete artifacts
- **WHEN** recovery observes the worktree and `openspec validate` exits successfully
- **THEN** recovery reuses the validated artifacts and continues through the existing native workflow without consuming a full regeneration turn.

#### Scenario: Invalid artifacts continue safely without Python generation
- **GIVEN** an orphaned invocation is in `PROPOSING` with `candidate_sha = null` and the worktree artifacts are incomplete or invalid
- **WHEN** recovery observes the worktree and native validation fails
- **THEN** recovery preserves the worktree and routes continuation through the native OpenSpec workflow, without fabricating artifacts from Python or discarding unrelated worktree state.
