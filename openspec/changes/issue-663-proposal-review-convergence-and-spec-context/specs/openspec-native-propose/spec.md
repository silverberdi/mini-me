## MODIFIED Requirements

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
