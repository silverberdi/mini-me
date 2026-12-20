# openspec-native-apply-and-verify Specification

## Purpose
Execute end-to-end implementation and automated test verification through official OpenSpec Apply and Verify workflows, managing self-correction loops and independent code review for high-complexity changes.

## Requirements

### Requirement: Full End-to-End OpenSpec Apply Execution
The system SHALL dynamically resolve and invoke the official OpenSpec Apply workflow for the configured implementer integration from workflow instructions verified as installed in the candidate worktree. This includes the existing Antigravity `.agent/workflows/opsx-apply.md` and Codex `.agents/skills/openspec-apply-change/SKILL.md` paths, and SHALL include OpenCode only when its official native Apply workflow, required CLI behavior, editing tools, and execution controls have been verified. The configured implementer SHALL recover the exact candidate branch, worktree, and Change name, SHALL invoke the resolved workflow, and SHALL complete implementation from beginning to end without artificial pauses or requesting continuation OKs for partial deliverables. Coordinator code SHALL NOT emulate task execution via string replacements or synthetic file edits.

#### Scenario: Implementer executes complete task set end-to-end
- **GIVEN** a candidate change in `READY TO APPLY` status in an isolated worktree
- **AND** the implementer agent has verified native Apply workflow installed in the project worktree
- **WHEN** mini me dispatches the configured implementer agent via `CliAgentRunner` without synthetic task emulations
- **THEN** the implementer executes the native OpenSpec Apply workflow
- **AND** modifies the project files as specified in `tasks.md`
- **AND** preserves the commit history and branch identity.

#### Scenario: Material specification drift triggers return to propose
- **GIVEN** an implementer actively executing OpenSpec Apply in the candidate worktree
- **WHEN** implementation reveals that the approved specification requires substantive architectural or contract modifications
- **THEN** the system halts Apply immediately
- **AND** routes the change back to the native Propose/Validate loop instead of permitting silent or unreviewed spec modifications.

#### Scenario: OpenCode Apply requires verified native workflow and controls
- **GIVEN** OpenCode is configured as the execution primary for a stage
- **WHEN** the installed OpenCode integration is checked for native OpenSpec Apply, file editing, tool permissions, candidate confinement, timeout, and output limits
- **THEN** OpenCode is eligible only if every required capability is observed and verified
- **AND** a catalog entry, text-only API, or successful Explore call alone SHALL NOT enable Apply
- **AND** a missing or unverifiable capability SHALL block before invocation with a specific reason

### Requirement: Mandatory Real Unit and E2E Test Execution
During Apply/Verify, the system SHALL execute real automated tests selected for the candidate change, based on files changed by that change and tests added or modified for it, within the candidate project's actual technological test conventions. If the project configuration defines deterministic verification commands in `project.checks`, the system SHALL prioritize executing those commands. In the absence of explicit project checks, the system SHALL dynamically detect the project's native test harness (such as root or subproject `package.json` with `npm test`, `Cargo.toml` with `cargo test`, `go.mod` with `go test`, or Python test configurations with `pytest`). When the candidate changeset creates or modifies one or more files under `alembic/versions/`, Apply/Verify SHALL execute `alembic upgrade head --sql` in the candidate worktree and SHALL require exit code 0, with the exact invocation, output, exit code, duration, and candidate SHA preserved as evidence. Tests executable in the current stage SHALL execute and pass with exit code 0 before that stage advances, with coordinator-observed evidence containing the exact command, exit code, duration, output, environment, and candidate SHA. A test that cannot execute in the current stage solely because it requires unavailable, non-reproducible external infrastructure MAY remain pending for the corresponding project's GitHub Actions check on the implementation PR, only when the same test is configured to run there and the check result can be verified against the exact candidate head SHA. Such a test SHALL remain pending and SHALL NOT be represented as passed until that check succeeds; the workflow SHALL wait automatically for a conclusive result before implementation PR merge and SHALL not create a human gate merely to request that the test be run. Missing test-database configuration, unsafe database targeting, absent CI coverage, unavailable CI evidence, failed checks, or failed offline Alembic generation SHALL NOT qualify for deferral or passing. The system SHALL reject skipped, mocked-out/vacuous, failed, or empty test execution as a passing result. When test selection or discovery cannot identify a supported test suite, the diagnostic failure SHALL accurately report the technology inspectable in the candidate worktree and SHALL NOT falsely report that Python or `pytest` was expected or omitted.

#### Scenario: Implementation includes passing unit and E2E tests with real test runner execution
- **GIVEN** the implementer completes source changes and writes corresponding unit, integration, or E2E tests executable in the current stage
- **WHEN** the Apply/Verify automated test gate runs
- **THEN** it executes the changed tests and relevant tests mapped to the changed source files, without invoking the complete project suite
- **AND** it preserves the exact test command, exit code, captured output, and candidate SHA as observable evidence
- **AND** it advances only when the selected tests execute and pass with exit code 0.

#### Scenario: Unrelated pre-existing test failure is outside the focused gate
- **GIVEN** the candidate change modifies one code area and an unrelated, pre-existing test fails outside the selected set
- **WHEN** the Apply/Verify automated test gate runs
- **THEN** the unrelated test is not run by that gate
- **AND** the focused gate's result is determined by the selected tests and their captured execution evidence.

#### Scenario: No relevant tests cannot produce a passing result
- **GIVEN** changed executable code has no tests selected by the documented mapping and no changed tests are present
- **WHEN** the Apply/Verify automated test gate attempts to execute its selection
- **THEN** it records that no tests were selected or collected
- **AND** it does not treat the empty selection as a passing test result or fall back to the complete suite.

#### Scenario: Root-level Node project executes native npm test suite
- **GIVEN** a candidate worktree with a root `package.json` declaring test scripts (such as a web application or Node service)
- **WHEN** the Apply/Verify automated test gate runs
- **THEN** it detects the root Node project manifest
- **AND** it executes `npm test` inside the candidate worktree root
- **AND** it records the observable command output, exit code, and execution evidence without demanding Python pytest files.

#### Scenario: Subfolder frontend project executes subfolder npm test suite
- **GIVEN** a monorepo candidate worktree with changes restricted to `frontend/` and a `frontend/package.json` manifest
- **WHEN** the Apply/Verify automated test gate runs
- **THEN** it executes `npm --prefix frontend test` inside the candidate worktree
- **AND** it records the test execution evidence.

#### Scenario: Explicit project checks override default detection
- **GIVEN** a project configuration that declares explicit verification commands in `project.checks`
- **WHEN** the Apply/Verify automated test gate runs
- **THEN** it executes the configured project check commands inside the candidate worktree
- **AND** it advances only when every executable check passes or every deferred check has an authorized same-SHA CI path and is tracked as pending.

#### Scenario: Integration test is deferred to matching project CI
- **GIVEN** a selected integration test requires external infrastructure unavailable in the current stage
- **AND** the project's implementation PR workflow is configured to execute that same test against an isolated test database
- **WHEN** Apply or Verify assesses the test
- **THEN** the test remains explicitly pending for the PR check and does not create a human gate
- **AND** the workflow retains the check identity and candidate SHA needed to match the result
- **AND** a passing check is not recorded until GitHub reports a conclusive success for that exact head SHA.

#### Scenario: Missing or failed deferred CI result blocks merge without a test gate
- **GIVEN** one or more tests are pending for the implementation PR CI check
- **WHEN** the required check is absent, pending, failed, or cannot be observed for the exact candidate head SHA
- **THEN** mini me does not mark those tests complete or merge the implementation PR
- **AND** it waits or reports the specific CI evidence failure through the existing observable workflow state without asking a human to execute an automatable test.

#### Scenario: Honest diagnostic on unsupported or missing test suite
- **GIVEN** a candidate change in a project lacking recognizable test manifests or configured checks
- **WHEN** the Apply/Verify automated test gate attempts execution
- **THEN** it halts fail-closed
- **AND** its failure diagnostic accurately describes the missing test declaration without attributing the failure to pytest unless Python test artifacts are genuinely present.

#### Scenario: Failing tests trigger immediate self-correction loop
- **GIVEN** the Apply/Verify automated test gate runs the selected tests
- **WHEN** a selected test fails or returns a non-zero exit code
- **THEN** the existing Apply self-correction flow receives the observed failure evidence
- **AND** the change does not advance until a subsequent focused execution passes.

#### Scenario: Migration changes require successful offline Alembic verification
- **GIVEN** a candidate changeset creates or modifies files under `alembic/versions/`
- **WHEN** the candidate is verified in the worktree or pre-flighted before PR1
- **THEN** the executor runs `alembic upgrade head --sql`
- **AND** the candidate advances only when offline SQL generation exits with code 0 and the relevant unit tests pass.

#### Scenario: Offline-incompatible migration stops PR progression
- **GIVEN** `alembic upgrade head --sql` fails because a migration uses active-connection inspection, an unprotected connection dependency, or invalid DDL
- **WHEN** the candidate verification gate processes the failure
- **THEN** verification fails early and preserves Alembic's exact error as recovery evidence for the same candidate
- **AND** the native Apply recovery receives that evidence
- **AND** the branch is not pushed and PR1 is not created until offline generation and relevant tests pass.

#### Scenario: Local verification proves migration interception without opening PR1
- **GIVEN** candidate verification tests cover both a compatible migration and a migration that fails in `--sql`
- **WHEN** those tests execute against the candidate verification flow
- **THEN** the compatible case passes the offline gate
- **AND** the incompatible case is intercepted locally with a non-zero result
- **AND** no PR1 creation path is invoked for the failing candidate.

### Requirement: Single-Pass Test Import Mapping
For each focused test-selection operation, the system SHALL parse each candidate pytest file's imports at most once and SHALL build an inverse module-to-tests index for direct imports. It SHALL use that index to find tests for changed source modules and SHALL NOT re-parse every test file for each changed module. Existing test path and module-name matching behavior SHALL remain unchanged.

#### Scenario: Import mapping indexes each test file once
- **GIVEN** a candidate has multiple changed source modules and multiple candidate pytest files
- **WHEN** the test selector builds direct-import relationships
- **THEN** it parses each candidate pytest file's AST once and records its imported modules in an inverse module-to-tests index
- **AND** it looks up each changed source module in that index without re-parsing test files
- **AND** it retains the existing test path, module-name, and direct-import selection results

### Requirement: Native OpenSpec Verify Executed by Implementer with Capability Verification
The system SHALL verify that the configured implementer agent has the official OpenSpec Verify workflow installed and compatible in the candidate worktree (`.agent/workflows/opsx-verify.md` for Antigravity or `.agents/skills/openspec-verify-change/SKILL.md` for Codex) before dispatching. If the Verify workflow is missing or unverified, the system SHALL block fail-closed, report the missing capability, and preserve the Request. Upon successful Apply, the system SHALL invoke the official OpenSpec Verify workflow using the SAME implementer agent that executed Apply (and NOT the thinking agent), utilizing the verified project context and preflighted capacity. Feasibility evaluation before this dispatch SHALL distinguish substantive architectural, contractual, critical-specification, or scope drift from descriptive refinements to already-completed tasks. A descriptive refinement whose only offered action is an affirmative acknowledgement without a divergent technical or design alternative SHALL not block Verify or create a synthetic `NEEDS_HUMAN` gate; it SHALL advance to the native Verify workflow with the non-blocking observation preserved for review.

#### Scenario: Implementer executes official verify workflow with observable artifact verification
- **GIVEN** Apply finished with all tests passing (exit code 0) in the candidate worktree
- **AND** the presence of the native OpenSpec Verify workflow is verified in the worktree
- **WHEN** mini me dispatches the same implementer agent to execute native OpenSpec Verify
- **THEN** the agent executes the official Verify workflow
- **AND** inspects that implemented files and tests match the change specifications
- **AND** produces an authentic verification report without synthetic Python bypasses.

#### Scenario: Missing native Verify blocks execution fail-closed
- **GIVEN** an implementer agent ready to verify completed code
- **WHEN** the implementer profile lacks the verified native OpenSpec Verify workflow in the candidate worktree
- **THEN** mini me halts execution immediately fail-closed
- **AND** reports the specific missing capability
- **AND** preserves the candidate worktree, branch, and PostgreSQL run record intact
- **AND** prevents further stage transitions without fabricating replacements or guessing shell commands.

### Requirement: Verify Failure Feedback Loop
If OpenSpec Verify fails, the system SHALL extract the authentic findings report, deliver it as context to the implementer agent in an official OpenSpec Apply correction prompt, re-execute the test suite, and re-run Verify up to the project's configured correction limit without human intervention.

#### Scenario: Verify failure initiates automatic correction pass
- **GIVEN** OpenSpec Verify reporting specification discrepancies, missing requirements, or incomplete tasks
- **WHEN** the correction loop counter is below the configured max attempts
- **THEN** mini me extracts the authentic Verify findings report
- **AND** dispatches the implementer agent with an Apply correction prompt containing the exact report
- **AND** verifies that fixes are applied, test suite passes (exit code 0), and OpenSpec Verify is re-executed.

#### Scenario: Verify correction budget exhaustion halts execution cleanly
- **GIVEN** persistent OpenSpec Verify failures
- **WHEN** the correction attempts reach the configured project limit
- **THEN** mini me marks the run as blocked
- **AND** preserves the worktree, findings report, and execution logs for human inspection without discarding the Request.

### Requirement: Post-Verify Complexity Routing
Upon successful completion of OpenSpec Verify, the system SHALL evaluate the change complexity determined during Propose: changes of low or moderate complexity SHALL transition directly to `READY FOR PR`, whereas changes of high complexity SHALL transition to `READY FOR INDEPENDENT REVIEW`.

#### Scenario: Low or moderate complexity transitions to ready for pr
- **GIVEN** a verified change whose classified complexity is low or moderate
- **WHEN** OpenSpec Verify succeeds
- **THEN** the operational stage emits `READY FOR PR`
- **AND** records that independent code review is not required per policy.

#### Scenario: High complexity transitions to independent review
- **GIVEN** a verified change whose classified complexity is high
- **WHEN** OpenSpec Verify succeeds
- **THEN** the operational stage emits `READY FOR INDEPENDENT REVIEW`
- **AND** schedules independent code review by the distinct review agent.

### Requirement: Independent Implementation Code Review for High Complexity
For high-complexity changes, the configured independent reviewer agent SHALL receive a read-only prompt containing the Request, approved proposal, specifications, code, the complete candidate diff without truncation, and test evidence. The reviewer SHALL NOT modify code or execute OpenSpec workflows, and SHALL evaluate requirement fulfillment, functional correctness, security, and scope. The review prompt SHALL require findings to use these severities: BLOCKER means the change cannot be implemented safely; MAJOR means a real correctness or security gap; MINOR means a non-blocking nit. The reviewer SHALL focus on new, material defects, SHALL NOT re-flag requirements already covered, and SHALL NOT request wording or formatting changes. Python coordinator code SHALL NOT return static `True` stubs.

#### Scenario: Independent reviewer approves implementation with structured verdict
- **GIVEN** a high-complexity change in `READY FOR INDEPENDENT REVIEW`
- **AND** a distinct read-only reviewer agent configured in project settings
- **WHEN** mini me dispatches the reviewer agent with diff, specs, and test execution evidence
- **THEN** the reviewer evaluates the code without write permissions or branch modifications
- **AND** emits an APPROVED verdict with written justification
- **AND** the coordinator records the review result in PostgreSQL and advances to `READY FOR PR`.

#### Scenario: Independent reviewer rejects with actionable findings
- **GIVEN** a high-complexity change under independent review
- **WHEN** the reviewer detects missing requirements, architectural defects, security issues, or regressions
- **THEN** the reviewer emits a CHANGES REQUESTED verdict with specific, actionable findings
- **AND** mini me routes the change back to the implementer agent via Apply correction prompt
- **AND** requires green test execution and OpenSpec Verify re-check before re-submitting to the reviewer.

#### Scenario: Reviewer receives the complete candidate diff
- **GIVEN** a high-complexity candidate whose diff exceeds 4,000 characters
- **WHEN** the independent code review prompt is prepared
- **THEN** the prompt includes the complete candidate diff without truncation.

#### Scenario: Code review findings converge on substantive defects
- **GIVEN** a high-complexity candidate under independent code review
- **WHEN** the reviewer evaluates its requirements, implementation, and complete diff
- **THEN** it reports only new, material correctness, security, or scope defects
- **AND** assigns BLOCKER, MAJOR, or non-blocking MINOR according to the stated severity definitions
- **AND** does not re-flag requirements already covered or request wording or formatting changes.

### Requirement: Guided Recovery of Partial OpenSpec Apply
When native Apply leaves automatic tasks incomplete without a terminal failure or human-required question, the system SHALL evaluate recovery from coordinator-observed evidence and, when progress is observable, retry the native workflow on the same Change, branch, worktree, and candidate. The structured outcome SHALL include completed and pending automatic tasks, candidate SHA/fingerprint, errors, blockers, and original human-required questions and options. Git SHALL provide changed-file and diff evidence, and the coordinator SHALL provide test results; agent self-report alone SHALL NOT establish task completion. A task may be marked `[x]` only when observed diff and passing relevant tests support completion. Recovery instructions SHALL describe observed prior work and pending work, direct the agent to mark supported completed tasks and preserve valid work, and remain distinct from reviewer findings supplied via `corrections`. Native Continue SHALL be used only when the workflow permits direct resumption. The hard limit of three Apply attempts and the no-progress limit SHALL apply per automatic recovery cycle. When an accepted response to an Apply exhaustion gate authorizes continuation, the system SHALL start a new cycle at 0/3 attempts and reset that cycle's no-progress count to zero; SHALL retain all prior invocation outcomes and the operator decision as immutable audit evidence. The human response SHALL NOT count as an Apply attempt. When a strictly validated native Update changes task dispositions before continuation, recovery SHALL reconcile only those explicitly changed dispositions against the validated Update checkpoint; all unaffected task progress and candidate identity SHALL remain subject to existing regression checks. A continuation-only response at a later Apply gate SHALL reuse the still-valid checkpoint and SHALL NOT replace it with an empty no-op Update result. Retries SHALL respect correction and budget limits and SHALL stop fail-closed on worktree, branch, or run identity change or observed regression.

#### Scenario: Partial Apply with progress is retried on the same candidate
- **GIVEN** native Apply leaves automatic tasks pending without terminal failure or human-required question
- **AND** pending task count decreased or candidate SHA/fingerprint changed with a non-empty diff since the previous attempt
- **WHEN** the coordinator prepares another native Apply invocation
- **THEN** it supplies factual task, Git, test, error, and prior-work context
- **AND** directs the agent to mark `[x]` only tasks supported by observed diff and passing relevant tests
- **AND** preserves valid work and keeps reviewer `corrections` separate
- **AND** reuses the same Change, branch, worktree, and candidate.

#### Scenario: Human-required question is preserved without consuming retry
- **GIVEN** native Apply returns a genuine `HUMAN_REQUIRED` question with options
- **WHEN** the coordinator handles the result
- **THEN** it presents the original question and options to the operator
- **AND** does not count it as a retry.

#### Scenario: Native Continue is limited to resumable operations
- **GIVEN** a partial Apply result
- **WHEN** the native workflow permits direct resumption
- **THEN** the coordinator may invoke native Continue
- **AND** otherwise uses a guided native Apply retry.

#### Scenario: An accepted Apply gate response starts a fresh bounded cycle
- **GIVEN** Apply recovery has stopped at its human gate after three attempts in the current cycle
- **WHEN** the operator's response is accepted and authorizes continuation
- **THEN** the next Apply recovery cycle begins with 0/3 attempts and zero no-progress attempts
- **AND** the prior cycle's attempts, results, and operator response remain available as historical evidence
- **AND** the same Run, Change, branch, worktree, and candidate identity are retained
- **AND** the human response itself is not counted as an Apply attempt.

#### Scenario: Authorized task reclassification is not treated as Apply regression
- **GIVEN** an accepted operator response causes a native OpenSpec Update that strictly validates for the same Run, Change, branch, worktree, and candidate
- **AND** the validated Update explicitly reclassifies one or more task dispositions
- **WHEN** Apply recovery compares the next outcome with its prior checkpoint
- **THEN** only the explicitly reclassified task dispositions are reconciled to the validated Update checkpoint
- **AND** regressions in unaffected task dispositions, candidate identity, changed-file evidence, or test results still stop recovery fail-closed.

#### Scenario: Continuation-only retry preserves the prior validated reclassification
- **GIVEN** a prior human-authorized native Update strictly validated one or more task reclassifications for the current Run, Change, branch, worktree, and candidate
- **AND** the subsequent Apply gate response only authorizes continuation and does not change criterion dispositions
- **WHEN** Apply recovery starts the next cycle
- **THEN** it reuses the prior validated reclassification checkpoint without dispatching a no-op native Update
- **AND** it continues to fail closed on regressions outside the previously reclassified task IDs.

#### Scenario: Retry limits and regression stop recovery
- **GIVEN** Apply remains incomplete in the current recovery cycle
- **WHEN** no-progress or three-attempt hard limits are reached, or worktree, branch, or run identity changes, or observed valid files, supported completed tasks, or passing tests regress outside a validated reclassification
- **THEN** automatic retries stop and the candidate and evidence are preserved for escalation
- **AND** configured correction and budget limits are respected.

#### Scenario: Verify waits for Apply readiness
- **GIVEN** automatic tasks remain without evidence-backed completion
- **AND** the native workflow has not declared Apply ready
- **WHEN** the coordinator evaluates the candidate
- **THEN** Verify is not dispatched.

#### Scenario: Simulated partial Apply recovery is deterministic
- **GIVEN** a deterministic simulated Apply runner returns a partial result followed by a completed result
- **WHEN** the recovery path is exercised
- **THEN** the retry receives observed corrective context and retains the candidate and worktree identity
- **AND** the simulated result is not represented as a real-agent invocation.

### Requirement: Apply preserves validation disposition and evidence provenance
Apply and Verify SHALL interpret validation tasks according to the strictly validated, currently active OpenSpec Change. A task explicitly deferred by an operator-authorized native Update SHALL remain visibly deferred or pending and SHALL NOT be marked complete without its required evidence. Evidence reported for a published version SHALL retain that source identity and SHALL NOT satisfy a candidate-specific criterion unless its immutable SHA is proven to match the candidate under review. Apply MAY continue with other work only when the updated Change permits it; Verify and PR readiness SHALL follow the updated acceptance criteria and fail closed when required evidence remains absent.

#### Scenario: Published-version evidence is not attributed to the candidate
- **GIVEN** the operator reports a validation performed on a published version
- **AND** that version's immutable SHA is absent or differs from the candidate SHA
- **WHEN** the coordinator records and evaluates the evidence
- **THEN** it identifies the evidence as belonging to the published version
- **AND** does not mark a candidate-specific task complete or claim candidate validation
- **AND** identifies the candidate evidence still required.

#### Scenario: Deferred criterion remains distinct from completed work
- **GIVEN** the operator-authorized OpenSpec Update explicitly defers a validation criterion
- **WHEN** native Apply processes the updated Change
- **THEN** it preserves the criterion's deferred/pending disposition and continues only with remaining work allowed by the updated Change
- **AND** it does not count the criterion as completed or as Apply progress
- **AND** Verify or PR preparation remains blocked if the updated acceptance criteria still require that evidence.

#### Scenario: No safe continuation from updated criteria
- **GIVEN** updated artifacts are invalid, ambiguous about whether deferred evidence gates completion, or inconsistent with the operator's explicit decision
- **WHEN** Apply or Verify evaluates readiness
- **THEN** it preserves the candidate and evidence and reports the exact unresolved criterion
- **AND** does not silently drop the criterion, mark it complete, or spend another Apply attempt on a generic retry.

### Requirement: Recovery of a lost validated Apply disposition checkpoint
When a pre-deployment Run has a durable Apply snapshot and an accepted operator action linked to a completed, strictly validated native OpenSpec Update, but a later no-op Update replaced the validated disposition details, the system SHALL detect the lost checkpoint from persisted evidence and SHALL NOT infer that the Update's task dispositions are still available or validated. It SHALL preserve the current Change, candidate, prior Apply snapshot, operator action, and native invocation history. It SHALL NOT mark pending or deferred tasks complete from the old snapshot or from published-version evidence without a matching immutable candidate SHA.

#### Scenario: Lost checkpoint is evidenced for the same candidate
- **GIVEN** an Apply-gated Run has a prior Apply snapshot and accepted operator action
- **AND** durable stage-invocation evidence records a completed and strictly validated native Update for the same Run, Change, branch, worktree, generation, and candidate SHA
- **AND** a later Update record is a no-op and lacks the original disposition detail
- **WHEN** recovery evaluates the Run
- **THEN** it keeps the Run gated and presents the prior snapshot, current task dispositions, accepted action, validated Update result, no-op result, and exact candidate identity for human review
- **AND** it preserves all tasks that remain pending or deferred as such
- **AND** it dispatches no Apply until the operator explicitly authorizes recovery.

#### Scenario: Evidence does not prove one unchanged candidate
- **GIVEN** the snapshot, accepted action, Update invocation, Run, Change, branch, worktree, generation, or candidate SHA is missing, ambiguous, active, or mismatched
- **WHEN** recovery evaluates the lost-checkpoint report
- **THEN** it keeps the Run stopped for human intervention
- **AND** it neither creates a new baseline nor dispatches Apply.

### Requirement: Executor runs browser-reproducible UI acceptance with Playwright
For browser-reproducible UI acceptance scenarios, the configured executor SHALL create or update tests in the repository's existing conventions and execute them through the project's declared runner during Apply or Verify. The test SHALL exercise the served candidate in a real Playwright browser, not substitute mocked browser assertions for end-to-end evidence. The result SHALL preserve the exact command, exit code, relevant output, and full candidate SHA. The runner SHALL use declared project checks and scripts from existing manifests; it SHALL NOT add a Mini Me Playwright wrapper, per-project installer orchestration, database table, or service.

#### Scenario: Playwright scenario passes against the candidate
- **GIVEN** a candidate contains a browser-reproducible UI acceptance criterion and a declared Playwright runner
- **WHEN** the executor runs the corresponding Apply or Verify task
- **THEN** the actual application candidate is exercised in Chromium through browser interactions
- **AND** the invocation, successful exit code, output, and candidate SHA are available as evidence.

#### Scenario: Browser test fails
- **GIVEN** the Playwright command executes and reports a failed assertion
- **WHEN** Apply or Verify processes the result
- **THEN** the failure and output are returned to the existing correction workflow
- **AND** the operator is not asked to repeat the browser test manually.

#### Scenario: Physical-device check remains deferred
- **GIVEN** browser tests pass but a follow-up requires a physical phone or tablet
- **WHEN** the executor completes the automated browser criteria
- **THEN** that follow-up remains identified as post-merge physical validation
- **AND** it is neither marked as passed nor used to block the automated Apply/Verify tasks.

### Requirement: Browser capability is available in the base execution runtime
The standard execution runtime SHALL expose the supported Playwright driver and Chromium browser before project work is admitted. Availability SHALL be observable without installing browser dependencies for each project or ticket.

#### Scenario: Base browser runtime is ready
- **GIVEN** the configured execution runtime has its supported Playwright/Chromium installation
- **WHEN** a browser test is dispatched
- **THEN** the executor can invoke it using the repository's declared test command without an onboarding-time browser installation.

### Requirement: Verify dispatch distinguishes native workflow from CLI validation
The system SHALL instruct the configured implementer to execute the installed native OpenSpec Verify workflow through its provider-specific dispatch command. The Verify prompt and installed Verify skill instructions SHALL identify `openspec validate --type change --strict <change-name>` as the CLI command for structural Change validation and SHALL NOT direct users or agents to run `openspec verify` as a CLI command. Clarifying CLI validation SHALL NOT replace, emulate, or bypass the native Verify workflow.

#### Scenario: Verify prompt names the real CLI validation command
- **GIVEN** a candidate has reached the Verify stage
- **WHEN** mini me builds the implementer's Verify prompt
- **THEN** the prompt retains the resolved provider-specific native Verify workflow dispatch
- **AND** identifies `openspec validate --type change --strict <change-name>` as structural CLI validation
- **AND** states that `openspec verify` is not a CLI command.

#### Scenario: Installed Verify skills preserve native provider dispatch
- **GIVEN** the Codex and Antigravity Verify instructions are installed in their canonical skill directories
- **WHEN** either instruction is read for a Verify operation
- **THEN** it distinguishes native workflow dispatch from structural CLI validation
- **AND** retains that provider's native invocation instructions.

### Requirement: Apply candidate is committed and frozen before Verify
After native Apply or an Apply correction completes, the system SHALL run the applicable candidate tests and, only after they pass, establish an immutable Git commit for the resulting candidate before dispatching native Verify. The Run's candidate identity and Verify invocation SHALL reference that exact commit SHA. The commit SHALL include only changes belonging to the candidate and SHALL NOT absorb unrelated workspace changes. Failed tests or an unobservable/failed commit SHALL prevent Verify dispatch and preserve the candidate for recovery. If Verify or a later correction changes candidate files, the changed candidate SHALL pass its applicable tests and be committed as a new SHA before Verify is dispatched again.

#### Scenario: Passing Apply candidate is frozen before Verify
- **GIVEN** native Apply or its correction has completed and the applicable candidate tests pass
- **WHEN** the Run is ready to dispatch native Verify
- **THEN** the candidate changes are committed on the existing candidate branch
- **AND** the Run records the resulting commit SHA as the candidate identity
- **AND** Verify is dispatched against that exact SHA.

#### Scenario: Test or commit failure prevents Verify dispatch
- **GIVEN** the candidate tests fail, Git cannot create or observe the candidate commit, or the resulting workspace still contains unaccounted candidate changes
- **WHEN** the Run is ready to dispatch Verify
- **THEN** Verify is not dispatched
- **AND** the Run preserves the worktree and records the observed failure for recovery.

#### Scenario: Unrelated workspace changes are excluded
- **GIVEN** unrelated staged or unstaged files are present in the candidate worktree
- **WHEN** the system creates the immutable candidate commit
- **THEN** those unrelated files are not included
- **AND** the Run does not claim a clean frozen candidate until its own changes and SHA are verified.

#### Scenario: A correction after the frozen commit requires a new candidate SHA
- **GIVEN** Verify or an authorized subsequent correction changes candidate files after a commit was recorded
- **WHEN** Verify is to be dispatched for the corrected candidate
- **THEN** the system runs the applicable tests and records a new commit SHA for the changed candidate
- **AND** it does not present the prior SHA as the corrected candidate.

### Requirement: Verified review corrections authorize guarded Apply re-entry
When a valid review result contains actionable corrections and the orchestration policy routes the same candidate back to implementation, the system SHALL authorize a new native Apply invocation using those observed corrections, without requiring an unrelated human recovery token. Re-entry SHALL remain bound to the same Run, Change, branch, worktree, and candidate lineage; SHALL preserve review findings and prior invocation evidence; and SHALL retain existing retry, budget, regression, and human-authorization limits. Review approval alone SHALL NOT bypass a genuine human gate or authorize a scope change.

#### Scenario: Review corrections resume Apply on the same candidate
- **GIVEN** a completed review records actionable corrections for the current candidate and the canonical workflow routes remediation to Apply
- **WHEN** the coordinator re-enters the Apply stage
- **THEN** it dispatches native Apply with the recorded corrections and valid invocation authority
- **AND** it reuses the same Run, Change, branch, worktree, and candidate lineage
- **AND** it retains prior attempts and applies existing retry and regression checks.

#### Scenario: Review correction cannot bypass identity or human authorization
- **GIVEN** review findings exist but the candidate identity changed, a required human decision remains unresolved, or the correction would exceed authorized scope
- **WHEN** Apply re-entry is evaluated
- **THEN** mini me blocks dispatch with the concrete reason and exposes any existing authorized recovery action
- **AND** it does not treat the findings themselves as authorization to change identity, scope, or human decisions.

### Requirement: Initial implementation E2E stays scoped to Change-requested behavior
During `APPLY` and `VERIFY`, prompt instructions and automatic candidate test selection SHALL scope unit and browser E2E execution solely to the files and specs requested by the authorized Change, rather than running an entire repository E2E regression suite.

#### Scenario: APPLY and VERIFY prompts mandate Change-scoped E2E execution
- **WHEN** `NativeOrchestrationCoordinator` builds the native `APPLY` or `VERIFY` prompt
- **THEN** the prompt explicitly instructs the agent to run only the unit and E2E tests/specs corresponding to the Change and never a full-repository regression suite.

#### Scenario: CandidateTestResolver scopes Node test execution when Change test files are present
- **GIVEN** a Node/JS candidate worktree without explicit `project_checks` where `changed_paths` includes specific `tests/*.test.js` / `*.spec.*` files
- **WHEN** `CandidateTestResolver.resolve` builds the `APPLY` test plan
- **THEN** it selects a scoped `node --test` command targeting those changed test files instead of invoking the global `npm run test:e2e` suite.
