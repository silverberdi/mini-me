# openspec-native-propose Specification

## Purpose
Coordinate the complete native OpenSpec Propose stage including Git workspace isolation, official OpenSpec Explore, official OpenSpec Propose, CLI strict validation, LLM-grounded complexity evaluation, and independent proposal review for high-complexity changes.

## Requirements

### Requirement: Git Branch and Worktree Preparation
The system SHALL retrieve the latest remote commit SHA of the configured base branch (`main`) from the remote repository via verified Git network fetch, SHALL create a dedicated branch named `request-<numero>-<slug-kebab>`, and SHALL prepare an isolated confined Worktree under the project's configured managed root using `WorktreeManager` before launching any workflow.

#### Scenario: Dedicated branch and worktree created from latest remote main
- **GIVEN** an eligible remote Request is admitted for execution
- **WHEN** mini me prepares the workspace
- **THEN** it executes a Git fetch for the configured remote base branch, resolves the remote commit SHA without fallback to unverified local branches, creates `request-<numero>-<slug-kebab>` pointing to that remote commit SHA, and mounts an isolated Worktree under the project's configured managed root.

#### Scenario: Existing branch and worktree preserved on continuation
- **GIVEN** a Request already has an existing valid branch and candidate worktree registered in durable state
- **WHEN** execution resumes for that Request
- **THEN** mini me verifies candidate branch identity and commit SHA against durable storage and reuses the existing worktree without overwriting or recreating it.

### Requirement: Native OpenSpec Explore with Autonomous Investigation
The system SHALL dynamically resolve the official OpenSpec Explore workflow for the thinking agent configured in the project profile (`Project.agent_profiles['thinking']`) based on workflows actually installed in the worktree and provider prompt transport. If the workflow is missing, not a regular file, or contains symlinks, the system SHALL block fail-closed, record the missing capability, and preserve the Request. The configured thinking agent SHALL be invoked through `CliAgentRunner` within the confined worktree and SHALL autonomously investigate the full issue text, comments, attachments, images, diagrams, design documents, and repository context. Explore completion SHALL be determined from the native workflow result and observable output/artifacts, not a required exact prose sentinel. A genuine structured `HUMAN REQUIRED` result SHALL preserve the original question and options. Missing, failed, or ambiguous execution evidence SHALL remain blocked with a concrete reason and an actionable existing recovery path; it SHALL NOT be converted into an opaque `PAUSED` state.

#### Scenario: Autonomous investigation by thinking agent emits READY TO PROPOSE
- **GIVEN** an admitted Request and an isolated worktree with the verified official Explore workflow
- **WHEN** the configured thinking agent completes Explore successfully and its native result and required outputs are observable, even if stdout omits a specific `READY TO PROPOSE` line
- **THEN** mini me records Explore as complete and proceeds through the existing OpenSpec Propose workflow
- **AND** it records the invocation evidence rather than inferring success from prose alone.

#### Scenario: True material ambiguity emits verbatim HUMAN REQUIRED protocol
- **GIVEN** an admitted Request where a core technical requirement cannot be resolved from repository and project context
- **WHEN** the native Explore workflow returns a genuine human-required question
- **THEN** mini me preserves the original question and options, presents them through the current human gate, and resumes only after an operator response
- **AND** it does not invent options or auto-authorize a human decision.

#### Scenario: Missing Explore workflow or failure to execute blocks fail-closed
- **GIVEN** a candidate worktree where the official Explore workflow is absent or the agent process fails
- **WHEN** Explore dispatch or result verification is attempted
- **THEN** mini me blocks advancement, preserves the candidate and run record, and reports the observed missing capability or execution failure with the recovery action available through the existing workflow.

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

### Requirement: Strict CLI Validation and Correction Loop
Following Propose execution, the system SHALL execute the official CLI command `openspec validate <change-name> --strict --no-interactive` in the worktree. If validation returns exit code 0, the change advances to complexity evaluation. If validation fails (exit code != 0), the system SHALL capture the exact CLI stdout/stderr report, deliver it to the thinking agent in an OpenSpec update correction prompt, and re-execute CLI validation up to the project's configured correction retry limit.

#### Scenario: Successful strict validation advances change
- **GIVEN** canonical change artifacts generated in `openspec/changes/<change-name>/`
- **WHEN** mini me runs `openspec validate <change-name> --strict --no-interactive`
- **THEN** the CLI process terminates with exit code 0 and empty error report, marking the stage VALIDATING as PASS.

#### Scenario: Validation failure triggers authentic agent correction pass
- **GIVEN** `openspec validate` returns a non-zero exit code with defect diagnostics
- **WHEN** the correction loop runs within the configured retry limit
- **THEN** mini me delivers the raw CLI diagnostics to the thinking agent, invokes the native update workflow, re-runs strict validation, and pauses preserving the worktree if retries are exhausted without achieving exit code 0.

### Requirement: Grounded Complexity Evaluation
Following successful strict validation and a passing task-executability assessment, the thinking agent SHALL evaluate the change complexity as `low`, `moderate`, or `high` based on architectural scope, risk, and touchpoints through an LLM evaluation prompt, recording its rationale in durable state. Complexity SHALL NOT be determined via deterministic keyword regex or static heuristic rules.

#### Scenario: Low or moderate complexity proceeds directly to Apply
- **GIVEN** a strictly validated OpenSpec change with every task assessed executable
- **WHEN** the thinking agent evaluates the change as `low` or `moderate`
- **THEN** the run records the complexity verdict and transitions directly to `READY TO APPLY`, skipping independent proposal review.

#### Scenario: High complexity mandates independent proposal review
- **GIVEN** a strictly validated OpenSpec change with every task assessed executable
- **WHEN** the thinking agent evaluates the change as `high`
- **THEN** the run transitions to `PROPOSAL_REVIEW`, mandating independent reviewer evaluation before Apply.

### Requirement: Independent Proposal Review for High Complexity
For high-complexity changes, the system SHALL invoke the configured independent reviewer agent (`Project.agent_profiles['independent_review']`), who MUST be a distinct agent from the thinking agent author. The reviewer SHALL be invoked with a read-only review prompt, SHALL NOT have write permissions or OpenSpec authoring CLI access, and SHALL evaluate requirement completeness, architectural simplicity, security, and testability. An unconditional `return True` or static stub SHALL NOT be accepted as proposal review. A valid review result whose findings contain no `BLOCKER` or `MAJOR` severity, including an empty findings list or findings exclusively of severity `MINOR`, SHALL converge without entering `proposal_review_escalation` or consuming a proposal-correction round. Before advancing such a result to `READY_TO_APPLY`, the system SHALL remove any stale `pending_proposal_revision` marker from the Run's `stop_details`. Results with at least one `BLOCKER` or `MAJOR` finding remain subject to the configured correction-round limit. Malformed, missing, unparseable, or ambiguous review output SHALL remain fail-closed and SHALL NOT be treated as approval or as a valid minor-only result. If substantive findings reach the configured attempt limit without approval, the system SHALL expose the available structured findings in the current human-gate payload and explain in simple Spanish what was found, where, why it matters, the requested correction, and why review stopped. It SHALL preserve original reviewer wording as labeled evidence and make the operator's required decision explicit. Native options, when present, SHALL be preserved verbatim; any system-generated alternatives SHALL be labeled as such and include consequences. When actionable findings all contain a non-empty `expected_correction`, the gate SHALL provide a complete system-generated correction directive that includes every such correction in reviewer order and SHALL NOT use a generic-only correction instruction. Selecting that alternative SHALL place its complete directive in the operator clarification and the resumed native OpenSpec Update invocation SHALL receive that accepted text. If a finding lacks a concrete expected correction or no safe complete directive can be composed, the system SHALL NOT invent missing instructions and SHALL allow free-text input. An operator response SHALL NOT by itself approve the proposal or bypass the required independent review.

The reviewer prompt SHALL require all findings, summaries, and expected corrections in clear, simple Spanish. When entering or resuming `PROPOSAL_REVIEW` without a prior recorded review result for the current candidate, including after an authorized proposal revision, the system SHALL classify the stage as ready for fresh dispatch rather than as ambiguous recovery. Whenever a proposal revision is pending (`pending_proposal_revision`), the coordinator SHALL complete the authorized correction by invoking the official OpenSpec Update workflow (`openspec-update-change`) before dispatching another independent review; it SHALL NOT re-dispatch the reviewer while that correction remains pending. When independent proposal review returns substantive findings or the operator authorizes proposal corrections through a human gate, the system SHALL dispatch the thinking agent using the official OpenSpec Update workflow, SHALL NOT dispatch `openspec-continue-change` when planning artifacts already exist, SHALL authorize stage re-entry in durable stage invocation guards, and SHALL release distributed recovery claims cleanly without leaving unexpired leases. Propose and Update SHALL receive a concise read-only inventory of at most 20 existing `openspec/specs/*/spec.md` file paths relevant to the current Change; this inventory SHALL identify paths only, SHALL be derived from the current repository context in deterministic order, and SHALL NOT generate or merge specification content or replace native OpenSpec workflows.

#### Scenario: Independent reviewer approves high-complexity proposal
- **GIVEN** a high-complexity proposal awaiting review
- **WHEN** the independent reviewer agent process executes in read-only confinement
- **THEN** the reviewer evaluates the proposal artifacts, returns an affirmative verdict with structured rationale, and mini me transitions the stage to `READY TO APPLY`.

#### Scenario: Independent reviewer rejects with actionable findings
- **GIVEN** a high-complexity proposal awaiting review
- **WHEN** the independent reviewer identifies at least one `BLOCKER` or `MAJOR` gap, missing scenario, or correctness/security issue
- **THEN** the reviewer outputs concrete actionable findings, and mini me routes the report back to the thinking agent via native OpenSpec Update, requiring re-validation and re-review.

#### Scenario: Minor-only review converges without blocking
- **GIVEN** a valid proposal-review result containing only `MINOR` findings, or no findings
- **WHEN** the coordinator evaluates the review result
- **THEN** the proposal advances without entering `proposal_review_escalation`
- **AND** no proposal-correction round is consumed for those minor-only findings.
- **AND** any stale `pending_proposal_revision` marker is removed from the Run's `stop_details` before advancement to `READY_TO_APPLY`.

#### Scenario: Malformed review output remains fail-closed
- **GIVEN** proposal-review output is malformed, missing, unparseable, or ambiguous
- **WHEN** the coordinator evaluates the review result
- **THEN** it does not treat the result as a valid minor-only review or as approval
- **AND** it follows the existing safe failure path.

#### Scenario: Attempt limit exposes actionable findings without approving the proposal
- **GIVEN** independent proposal review reaches its configured attempt limit with one or more `BLOCKER` or `MAJOR` findings
- **WHEN** the workflow escalates to the operator
- **THEN** the active gate includes the available finding details and an understandable Spanish decision request
- **AND** accepting the operator's response does not set an approved verdict or skip required independent review.

#### Scenario: Generated correction directive covers every actionable finding
- **GIVEN** independent proposal review reaches its configured attempt limit
- **AND** every actionable finding includes a non-empty `expected_correction`
- **WHEN** the system prepares the current human gate
- **THEN** it offers a clearly labeled system-generated correction alternative whose displayed directive includes every substantive finding's expected correction in the original reviewer order
- **AND** any native options remain available with their original wording
- **AND** the directive is not reduced to a generic-only correction instruction.

#### Scenario: Selecting the correction alternative resumes Propose with the full directive
- **GIVEN** the operator selects the system-generated correction alternative
- **WHEN** the existing response path accepts the response and resumes the same proposal revision
- **THEN** the clarification field and accepted operator response contain the complete displayed directive
- **AND** native OpenSpec Update receives that exact accepted text on the same Run and Change
- **AND** the revised proposal remains subject to the configured independent review.

#### Scenario: Incomplete reviewer corrections do not produce invented instructions
- **GIVEN** at least one substantive finding is missing a concrete `expected_correction`
- **WHEN** the system prepares the current human gate
- **THEN** it preserves and displays the available reviewer evidence
- **AND** it does not fill the gap with guessed corrective text or present a generic correction option as complete
- **AND** it allows the operator to provide free-text direction.

#### Scenario: Pending revision completes native Update before another review
- **GIVEN** a proposal revision is pending (`pending_proposal_revision`) after proposal-review escalation or authorized correction
- **WHEN** the same Run resumes
- **THEN** the coordinator invokes and completes the official `openspec-update-change` workflow first
- **AND** only after the correction completes does it dispatch a new independent review
- **AND** it does not dispatch `openspec-continue-change` for existing planning artifacts.

#### Scenario: Proposal review corrections dispatched via native Update workflow
- **GIVEN** a proposal has completed planning artifacts and pending reviewer findings (`pending_proposal_revision`)
- **WHEN** mini me re-enters the proposal authoring stage to apply substantive corrections
- **THEN** it resolves and dispatches the official `openspec-update-change` workflow with operation `update`
- **AND** the prompt includes reviewer findings and any operator clarification
- **AND** it does not dispatch `openspec-continue-change`.

#### Scenario: Propose and Update receive related spec path inventory
- **GIVEN** relevant existing specifications are present under `openspec/specs/*/spec.md`
- **WHEN** the thinking agent receives native Propose or Update context for a Change
- **THEN** it receives a concise read-only list of no more than 20 relevant specification paths in deterministic order
- **AND** mini me does not generate specification content or replace the native workflow.

#### Scenario: Authorized revision permits stage re-entry on same candidate
- **GIVEN** a candidate worktree with an existing completed or failed propose invocation
- **WHEN** stage entry is evaluated with an authorized revision or retry
- **THEN** the invocation is permitted without blocking fail-closed and returns a valid stage claim context.

#### Scenario: Ambiguous or rejected invocation releases dispatch claim cleanly
- **GIVEN** stage invocation claim is refused during native dispatch
- **WHEN** the native dispatch path handles the refusal
- **THEN** it marks the action ambiguous and releases the distributed recovery claim
- **AND** it does not leave an active lease blocking subsequent scheduling cycles.

#### Scenario: Fresh proposal review dispatches without ambiguous pause on re-entry
- **GIVEN** a Run entering or resuming `PROPOSAL_REVIEW` after proposal creation or an authorized revision
- **WHEN** the coordinator finds no recorded review result for the current candidate
- **THEN** it classifies the stage as ready for fresh review dispatch
- **AND** it does not pause the Run for ambiguous recovery authorization.
### Requirement: Evidence-backed task executability before proposal acceptance
After native Propose and strict validation, the system SHALL assess every OpenSpec task required for delivery. Each assessment SHALL identify the task, the stage at which it is performed, its responsible actor, the capability and dependencies needed by that stage, and observable completion evidence, tied to repository or project evidence. Each acceptance scenario SHALL map to one or more tasks and the stage-specific evidence that will satisfy it. The proposal SHALL establish an authorized executable path for every mandatory task across its planned stages. A future-stage capability need not be available before Apply, but its responsible actor and authorized path SHALL be evidenced rather than assumed; the capability and result SHALL be verified before entering the stage that consumes them. The system SHALL evaluate a dependency at the transition that first requires it: a deliverable produced by Apply SHALL NOT be required before Apply, and an unmet dependency for Verify or a later stage SHALL NOT by itself prevent entry to Apply. Later-stage work SHALL remain explicitly pending and SHALL be checked before entering the stage that needs it. A task with no responsible actor or no authorized executable path in any planned stage SHALL keep the proposal unaccepted. Unknown task stage or dependency mapping SHALL keep the assessment incomplete and be reported as a gap, without claiming that a specific external capability is unavailable before Apply. The active gate SHALL identify the blocked transition, affected task, and evidence needed to re-evaluate it. A project CI/CD deployment that occurs only after PR merge SHALL NOT count as candidate preview capability before a stage that explicitly requires pre-merge candidate validation; Mini Me SHALL NOT add deployment capability, mark future tasks complete, or allow free-text authorization to override a real unmet dependency. After the Request, task plan, or project capability evidence changes, the system SHALL re-run native OpenSpec Update/strict validation as applicable and reassess the affected tasks against the resulting artifact and capability evidence.

When the operator selects the active feasibility gate option to update the proposal, the system SHALL invoke the installed native OpenSpec Update workflow for the same Run and Change, pass the gate's observed blockers and the complete persisted structured assessment (task feasibility, scenario coverage, candidate SHA, and artifact/context hashes) as corrective context, strictly validate the resulting artifacts, and reassess them against their new hashes. The Update context SHALL identify malformed task references and missing, extra, or duplicate scenario mappings from that assessment so native Update can reconcile them against the authoritative OpenSpec task/scenario inventory. That selection authorizes the revision but SHALL NOT itself satisfy or bypass any feasibility blocker. Selecting an evidence option SHALL NOT invoke Update and SHALL require the cited evidence to be independently observed.

#### Scenario: All tasks have confirmed executable paths
- **GIVEN** a strictly validated proposal whose tasks each identify an authorized actor, execution stage, stage dependencies, and observable evidence
- **AND** each acceptance scenario maps to task evidence at its required stage
- **AND** dependencies required before Apply are currently satisfied
- **WHEN** executability is assessed before complexity or review
- **THEN** the assessment is persisted against the exact proposal artifact hashes and project capability evidence
- **AND** the workflow proceeds to complexity evaluation.

#### Scenario: Apply creates an artifact required by a later task
- **GIVEN** a task creates a package manifest, build script, or other artifact during Apply
- **AND** a later task consumes that artifact
- **WHEN** executability is assessed before Apply
- **THEN** the created artifact is not treated as a precondition to enter Apply
- **AND** the later task remains pending until the artifact is produced and verified.

#### Scenario: Later-stage preview dependency does not block Apply
- **GIVEN** a task requires a candidate-SHA-matched preview before Verify or another explicitly later stage
- **AND** no such preview exists yet
- **AND** the task has an identified project-owned path for that later stage
- **WHEN** executability is assessed before Apply
- **THEN** the proposal may advance to Apply
- **AND** the preview task remains pending and is checked before entering the stage that requires it
- **AND** the system does not claim that the preview or validation is complete.

#### Scenario: Required dependency blocks the transition that needs it
- **GIVEN** a task requires a verified preview before the next transition into Verify
- **AND** the candidate-SHA-matched preview is unavailable
- **WHEN** the workflow is about to enter Verify
- **THEN** that transition is held at the existing human gate
- **AND** the gate identifies the exact task, missing preview evidence, and responsible actor
- **AND** no Verify attempt is started or consumed.

#### Scenario: Human-only evidence has no confirmed participant or available candidate
- **GIVEN** a proposed task requires physical-device testing or an observation session
- **AND** the task is assigned to a later human-validation stage
- **WHEN** executability is assessed before Apply
- **THEN** the task remains pending for that later stage and is not represented as automated Apply work
- **AND** Apply is not blocked solely because the candidate or participant is not yet available.

#### Scenario: Mandatory task has no authorized execution path
- **GIVEN** a mandatory task has no responsible actor or no authorized capability path in any planned stage
- **WHEN** task executability is assessed before proposal acceptance
- **THEN** the proposal remains unaccepted
- **AND** the gate names the task and the missing decision or capability needed to define a valid path.

#### Scenario: Missing or unverifiable current-stage evidence fails closed
- **GIVEN** an assessment omits a task or stage, names an unconfigured actor, cites an absent capability needed by the next transition, or cannot verify a dependency required before that transition
- **WHEN** the assessment is validated
- **THEN** the current transition is held with the exact task, stage, and evidence gap
- **AND** a free-text operator response alone cannot advance it.

#### Scenario: Acceptance scenarios have stage-specific task evidence
- **GIVEN** a strictly validated proposal with acceptance scenarios spanning multiple workflow stages
- **WHEN** task executability is assessed
- **THEN** each scenario maps to one or more tasks and evidence produced at the stage that satisfies it
- **AND** an unmapped scenario keeps the assessment incomplete without inventing an external dependency.

#### Scenario: Updated Request or capability evidence allows reassessment
- **GIVEN** a transition is held because a dependency required by that stage is unavailable
- **AND** the original Request or project capability evidence is updated and verified
- **WHEN** the native proposal artifacts are updated and strictly validated
- **THEN** the system re-assesses affected tasks against the new artifact and capability evidence hashes
- **AND** advances only if dependencies required by the next transition now have a confirmed path.

#### Scenario: Operator selects native Update from the feasibility gate
- **GIVEN** a proposal-feasibility gate offers an explicit option to revise the proposal through native OpenSpec Update
- **WHEN** the operator selects that exact option
- **THEN** the same Run and Change resume through the installed native OpenSpec Update workflow with the persisted blockers, structured task/scenario assessment, candidate SHA, and artifact/context hashes as corrective context
- **AND** invalid task references and missing, extra, or duplicate scenario mappings are identified for correction against the authoritative OpenSpec inventory
- **AND** the updated artifacts undergo strict CLI validation before feasibility is reassessed against their new hashes
- **AND** the operator's selection does not itself satisfy a blocker or dispatch Apply.

#### Scenario: Evidence option does not silently revise the Change
- **GIVEN** a proposal-feasibility gate offers an option to provide missing evidence
- **WHEN** the operator selects that option without new verifiable evidence
- **THEN** native OpenSpec Update is not dispatched
- **AND** the proposal remains unaccepted with the existing blocker and the evidence required to resolve it.

### Requirement: Execution feasibility accepts verified stage-workflow evidence
When evaluating an Apply task assigned to the configured execution role, the system SHALL treat verified evidence for the configured role's native Apply workflow as sufficient to establish the actor's execution capability. It SHALL NOT require a redundant task-level `profile:execution` evidence reference in addition to `workflow:execution:apply`. The configured execution profile and the native workflow capability MUST still be independently verified from project/worktree configuration, and unknown, missing, or failed workflow evidence SHALL remain a blocker.

#### Scenario: Native Apply workflow proves execution capability without a duplicate profile reference
- **GIVEN** a strictly validated Apply task assigned to `execution`
- **AND** the project's configured execution profile is verified
- **AND** the task cites verified `workflow:execution:apply` evidence but does not repeat `profile:execution`
- **WHEN** proposal feasibility is assessed
- **THEN** the execution capability is treated as satisfied
- **AND** the task is not blocked solely for omitting the redundant profile reference.

#### Scenario: Missing or invalid native workflow evidence remains fail-closed
- **GIVEN** an Apply task assigned to `execution`
- **AND** its configured execution profile is missing or `workflow:execution:apply` is absent, unknown, or failed
- **WHEN** proposal feasibility is assessed
- **THEN** the task remains blocked with the specific missing or unverified capability
- **AND** no report wording or operator text can substitute for that evidence.

### Requirement: Correctable feasibility reports receive bounded corrective reassessment
Before opening a proposal-feasibility human gate, the system SHALL allow at most two corrective reassessments when the existing feasibility validator identifies objective report-shape, task/scenario mapping, or stage-order errors that can be corrected by revising the report. Each reassessment SHALL receive the concrete validator diagnostics and the same observed candidate, task inventory, scenario inventory, and capability evidence. These retries SHALL NOT convert missing or unknown evidence, real capability blockers, provider/CLI execution failures, or security failures into executable results. After the limit, or for any non-correctable blocker, the system SHALL preserve the diagnostics and use the current human-gate path.

#### Scenario: Correctable task-stage inconsistency is reassessed before escalation
- **GIVEN** the feasibility report assigns a precondition to a stage later than the task that needs it
- **AND** no real missing capability or evidence blocker is present
- **WHEN** validation returns the concrete stage-order diagnostic and the corrective limit has not been reached
- **THEN** the configured thinking agent receives that diagnostic for a bounded reassessment
- **AND** a human gate is not opened solely for the first correctable report inconsistency.

#### Scenario: Corrected report passes while retaining evidence requirements
- **GIVEN** a corrective reassessment returns a structurally valid report with correct task stages and mappings
- **AND** every capability and precondition needed before Apply has independently verified evidence
- **WHEN** the report is revalidated
- **THEN** the assessment may proceed to the existing complexity decision
- **AND** no prior or later-stage evidence is marked complete without observation.

#### Scenario: Corrective limit or real blocker preserves fail-closed behavior
- **GIVEN** two corrective reassessments have been used or the report identifies missing, unknown, or failed evidence
- **WHEN** feasibility is evaluated
- **THEN** no further reassessment is dispatched for that blocker
- **AND** the current gate names the unresolved evidence or diagnostic and preserves the candidate and assessment history.

### Requirement: Proposal-feasibility gate always offers the canonical native Update action
A blocked proposal-feasibility gate SHALL include a selectable, clearly identified option that the existing response path recognizes as authorization to run the installed native OpenSpec Update workflow for the same Run and Change. Agent-generated resolution text MAY be preserved as additional guidance but SHALL NOT replace or make the canonical Update action unselectable. Selecting Update SHALL authorize only the native revision and strict revalidation; it SHALL NOT itself clear a feasibility blocker or authorize Apply.

#### Scenario: Canonical Update action remains selectable beside agent-generated options
- **GIVEN** a blocked feasibility report includes free-form resolution options that do not contain the recognized OpenSpec Update action
- **WHEN** the human gate is created
- **THEN** the gate retains the agent-generated options and also includes the canonical native OpenSpec Update action
- **AND** selecting that action resumes the same Run and Change through native Update with the persisted diagnostics and assessment.

#### Scenario: Update selection cannot waive an unresolved blocker
- **GIVEN** the operator selects the canonical native OpenSpec Update action
- **WHEN** Update completes or fails
- **THEN** the resulting artifacts are strictly validated and feasibility is reassessed against current evidence
- **AND** Apply remains blocked unless the reassessment establishes an executable path.

### Requirement: Native Propose receives observed project test-tool context
Before dispatching the configured thinking agent to native OpenSpec Propose and feasibility assessment, mini me SHALL provide a read-only inventory of configured checks and test tooling declared in the candidate repository's `package.json`, `pyproject.toml`, and `Makefile`, including relevant existing test scripts and the observable Playwright/Chromium runtime capability. It SHALL NOT execute package hooks or infer undeclared dependencies, and it SHALL NOT add a project-onboarding installer or database metadata for this inventory.

#### Scenario: Proposal uses existing browser test tooling
- **GIVEN** a repository declares a Playwright test script in `package.json` and its execution runtime exposes Chromium
- **WHEN** the thinking agent proposes a UI change
- **THEN** the native proposal receives those observed commands and runtime facts
- **AND** it does not invent another browser package, install flow, or operator-run test.

#### Scenario: Repository has no declared test runner
- **GIVEN** the repository has no configured checks or recognized test command in the inspected manifests
- **WHEN** the thinking agent proposes a change
- **THEN** mini me reports the absent evidence accurately
- **AND** it does not claim a particular dependency is installed or turn that absence into an operator task.

### Requirement: Browser-reproducible UI work belongs to the executor
The feasibility assessment SHALL assign validation of UI behavior reproducible in a real browser to the configured execution agent in the ordinary Apply or Verify stage. It SHALL NOT assign such a task to the operator or `human_validation`. Human tasks MAY remain for an actual human decision or physical-device-only evidence, scheduled after merge so they do not block automated browser work or its delivery.

For each acceptance scenario, the assessment SHALL identify its verification mode (`browser`, `physical_device`, `human_decision`, or `other`). The existing feasibility validator SHALL reject a `browser` scenario mapped outside an executor-owned Apply/Verify task, and SHALL keep `physical_device` and `human_decision` scenarios operator-owned at `human_validation`.

#### Scenario: Browser-reproducible acceptance scenario is feasible
- **GIVEN** an acceptance scenario covers navigation, responsive viewports, asynchronous UI state, or concurrent browser sessions that Playwright can reproduce
- **WHEN** feasibility assesses its OpenSpec task mapping
- **THEN** the task is assigned to the configured executor for Apply or Verify with observable browser evidence
- **AND** the scenario does not create a `HUMAN_REQUIRED` test gate.

#### Scenario: Physical-device evidence is distinct from browser evidence
- **GIVEN** a criterion requires hardware behavior that browser emulation cannot establish
- **WHEN** the proposal assigns its verification
- **THEN** it is identified as a post-merge physical-device follow-up
- **AND** it is not represented as a prerequisite to executing or completing browser-automatable tasks.

#### Scenario: Browser scenario is mapped to an operator
- **GIVEN** the feasibility report classifies an acceptance scenario as browser-reproducible
- **WHEN** it maps that scenario to an operator or a stage outside Apply/Verify
- **THEN** the existing feasibility validator rejects the inconsistent mapping for correction
- **AND** it does not represent the browser check as a human test gate.

### Requirement: Empty stage-precondition references do not create a standalone blocker
When a validated task assessment reaches a stage-specific dependency check and a declared precondition has an empty `evidence_refs` list, the system SHALL NOT create a blocker solely because the list is empty. The system SHALL continue to block missing or unverified required capabilities and any non-empty evidence reference that is unknown, absent, or unverified. This rule SHALL NOT satisfy a real dependency or replace evidence when the task assessment identifies one.

#### Scenario: Empty evidence list does not stop a transition by itself
- **GIVEN** a validated task assessment with a precondition for the current stage and `evidence_refs: []`
- **AND** every required stage capability is verified
- **WHEN** the system checks blockers before that stage
- **THEN** the empty list alone produces no blocker or human gate
- **AND** the assessment does not claim that an external dependency was verified.

#### Scenario: Non-empty unknown evidence remains fail-closed
- **GIVEN** a validated task assessment with a non-empty evidence reference that cannot be verified
- **WHEN** the system checks blockers before the referenced stage
- **THEN** it blocks that transition with the unresolved reference
- **AND** it does not treat an empty or unrelated reference as evidence for it.

### Requirement: Feasibility comparison ignores only cosmetic task metadata
When comparing an assessed OpenSpec task inventory with the current task inventory at a stage transition, the system SHALL identify tasks by their canonical `X.Y` task IDs and SHALL compare task descriptions after trimming surrounding whitespace, collapsing redundant whitespace, and removing only recognized status tags `[DIFERIDA]`, `[DEFERRED]`, and `[OPTIONAL]` that appear immediately after the task ID. The system SHALL preserve strict blocking for missing, extra, renamed, or substantively changed tasks and SHALL NOT relax checkbox completion, scenario coverage, dependency, or evidence checks. Assessment records SHALL retain enough source information to perform this comparison against the exact assessed task text; for a legacy record without that information, the system SHALL recover the source from its recorded candidate revision when possible and SHALL otherwise retain the existing fail-closed behavior.

#### Scenario: Status tag and redundant whitespace do not invalidate an assessed task
- **GIVEN** a task was assessed with a canonical task ID and description
- **AND** its current description differs only by surrounding or redundant whitespace or one recognized status tag immediately after the task ID
- **WHEN** stage feasibility compares the task inventories
- **THEN** it treats the task description as unchanged
- **AND** continues to evaluate its completion status and evidence normally.

#### Scenario: Substantive task edits and inventory changes remain blockers
- **GIVEN** an assessed task is removed, added, renamed, or its substantive description is changed
- **WHEN** stage feasibility compares the task inventories
- **THEN** it reports the task inventory or description change
- **AND** holds the transition for native OpenSpec Update and strict validation.

#### Scenario: Legacy task assessment uses its exact recorded revision
- **GIVEN** a persisted assessment predates canonical task-text metadata
- **AND** it includes a candidate revision from which the assessed task text can be recovered
- **WHEN** a status tag or cosmetic whitespace is added to the current task description
- **THEN** the system compares normalized current text with the description recovered from that exact revision
- **AND** does not treat the annotation as a substantive task edit.

#### Scenario: Missing legacy source remains fail-closed
- **GIVEN** a legacy assessment has only a task hash and its assessed task text cannot be recovered from the recorded candidate revision
- **WHEN** the current task text no longer matches the stored hash
- **THEN** the system reports that the assessed task source is unavailable
- **AND** does not infer that the change is cosmetic or advance the transition.

### Requirement: Approved proposal corrections refresh the reviewed feasibility baseline
After an authorized proposal correction is accepted by the independent reviewer, the system SHALL bind the task and scenario reference hashes used for subsequent stage checks to the exact approved proposal artifacts. The approval record and refreshed reference hashes SHALL be persisted atomically in the same PostgreSQL transaction; a restart SHALL NOT leave one persisted without the other. Before advancing, it SHALL re-run the existing strict OpenSpec validation and feasibility checks against that version. A hash refresh SHALL NOT by itself certify changed task/scenario inventories, mappings, or execution preconditions; unresolved or newly changed feasibility evidence SHALL continue to block advancement.

#### Scenario: Approved wording correction does not create a false drift gate
- **GIVEN** an independent reviewer requested a proposal correction and approved the corrected proposal
- **AND** the corrected task and scenario inventory remains feasible under the existing assessment
- **WHEN** the Run checks readiness to advance
- **THEN** it records the reference hashes of the exact reviewer-approved artifacts
- **AND** it persists those hashes in the same transaction as the approval of that review result
- **AND** it does not raise a drift gate solely because those approved artifacts differ from their pre-review hashes
- **AND** it retains the existing strict validation and feasibility evidence.

#### Scenario: Review approval and hash refresh commit atomically
- **GIVEN** a corrected proposal has been approved and its reference hashes are ready to persist
- **WHEN** PostgreSQL commits or rolls back the review result
- **THEN** the approval and refreshed hashes are both durable or neither is durable
- **AND** recovery does not observe a mixed state that treats an uncommitted approval or hash refresh as authoritative.

#### Scenario: Approved correction changes feasibility-relevant content
- **GIVEN** a reviewer-approved correction changes task/scenario identities, their mapping, or a task's execution preconditions
- **WHEN** the Run checks readiness to advance
- **THEN** it re-evaluates the affected feasibility evidence against the approved artifacts
- **AND** it remains blocked if the changed content is missing, invalid, or not executable
- **AND** it does not treat refreshed hashes alone as approval of the changed feasibility.

### Requirement: Native Propose prompts require a scenario for each delta-spec requirement
The native Propose instruction SHALL explicitly remind the configured thinking agent that every `Requirement` in every delta specification must include at least one `#### Scenario:` block. The system SHALL continue to use the installed native OpenSpec workflow and strict OpenSpec CLI validation as the authorities for artifact creation and validity; the prompt reminder SHALL NOT replace or weaken those checks.

#### Scenario: Propose is instructed to include scenarios for every requirement
- **GIVEN** the system prepares the prompt for a native OpenSpec Propose invocation
- **WHEN** the prompt is dispatched to the configured thinking agent
- **THEN** it explicitly requires at least one scenario under every requirement in each delta specification
- **AND** the resulting change is still checked by the strict OpenSpec CLI validator before it advances.

#### Scenario: Missing scenario remains invalid after the prompt reminder
- **GIVEN** a proposed delta specification contains a requirement without a scenario
- **WHEN** strict OpenSpec validation evaluates the change
- **THEN** the change does not pass validation or advance as valid
- **AND** the system reports the validator's observed diagnostic without fabricating a passing result.

### Requirement: Test tasks declare a safe, stage-appropriate execution path
After native Propose and strict validation, the system SHALL assess database-backed test tasks against the project's explicit test-database configuration and available execution stages. The proposal SHALL identify the responsible stage, safe database identity and host environment-variable reference (without secret material), executable test command, and observable completion evidence. A required test with an available authorized path SHALL NOT be converted into a human gate merely because the agent did not inspect or use that path. A test that requires external infrastructure unavailable before PR MAY be assigned to the matching project CI check as a later-stage task only when that check runs the same test against an isolated test database and is bound to the candidate SHA. Missing or unsafe database configuration, an absent CI path, or an unmapped test SHALL remain a concrete feasibility blocker rather than being labeled automatable or passed.

#### Scenario: Configured test database makes integration task executable
- **GIVEN** a project has a configured test database identity and host environment-variable reference
- **AND** the relevant command can execute in Apply or Verify
- **WHEN** proposal task feasibility is assessed
- **THEN** the task is assigned to that stage with evidence from the configured check and its observed result
- **AND** feasibility does not request a human to run the check.

#### Scenario: Apply-created database artifacts are not preconditions
- **GIVEN** the Change creates or updates a migration, schema, or test command during Apply
- **WHEN** feasibility is assessed before Apply
- **THEN** those planned deliverables are recorded as Apply tasks and are not treated as already-existing preconditions
- **AND** any required test database access is evaluated only at the stage that needs to execute it.

#### Scenario: Brownfield database has no isolated test target
- **GIVEN** the project uses PostgreSQL but has no configured isolated test database or safe host reference
- **WHEN** a mandatory database-backed task is assessed
- **THEN** feasibility reports the missing project configuration or provisioning evidence as the specific blocker
- **AND** it does not silently use Mini Me's database, production, an ambient URL, or a human gate as a substitute.

### Requirement: Propose recognizes sufficient local contingencies
When the native Propose workflow finds an unavailable external integration but a local fallback can satisfy the intended functional requirement, the thinking agent SHALL assess and record the fallback's functional sufficiency. The evidence record SHALL identify `status: fallback_applied` and `blocking: false` when the fallback is sufficient. The proposal SHALL NOT require a blocked status solely because the external integration is unavailable in that case.

#### Scenario: Local fallback satisfies the requirement
- **GIVEN** an external integration is unavailable during proposal investigation
- **AND** an available local fallback functionally satisfies the relevant acceptance criterion
- **WHEN** the thinking agent prepares the OpenSpec proposal and evidence record
- **THEN** the evidence records `status: fallback_applied` and `blocking: false`
- **AND** a mapped focused Apply or Verify scenario checks the fallback's functional sufficiency
- **AND** the proposal does not mark the satisfied criterion as blocked.

#### Scenario: Fallback does not satisfy the requirement
- **GIVEN** an external integration is unavailable during proposal investigation
- **AND** no available fallback satisfies the required behavior
- **WHEN** the thinking agent prepares the OpenSpec proposal
- **THEN** it records the actual missing behavior and evidence
- **AND** it does not claim `fallback_applied` or `blocking: false` without functional support.

#### Scenario: External integration check has a matching CI path
- **GIVEN** a required integration test cannot execute in Apply or Verify because its external infrastructure is unavailable there
- **AND** the project CI runs the same test on the implementation PR using an isolated test database
- **WHEN** feasibility is assessed
- **THEN** the task is assigned to that CI check and its result is required before merge
- **AND** proposal acceptance does not require the not-yet-created PR check result.
