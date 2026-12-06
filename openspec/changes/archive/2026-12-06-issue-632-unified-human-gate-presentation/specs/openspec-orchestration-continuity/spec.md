## MODIFIED Requirements

### Requirement: Human gates explain affected evidence and the consequences of available actions
Every human-gate payload SHALL identify the condition that stopped the Run and the affected requirement, task, or other relevant evidence when applicable. When the gate is caused by changed proposal/task content, the payload SHALL include a readable before/after diff for the affected items. The payload fields `diff`, `affected_items`, and `option_explanations` SHALL be optional; existing and historical payloads without them SHALL remain valid. Every presented action option SHALL explain the concrete action and its consequence for the Run when an explanation is available. The system SHALL preserve native question/option values and their authorization meaning, distinguish native options from system-generated options or explanations, and SHALL NOT invent a diff or evidence that it cannot observe. When no artifact diff applies or one cannot be observed, the payload SHALL state that fact and include the available evidence or diagnostic instead of implying a diff exists. The current gate SHALL use one consistent presentation contract across Explore, Propose, ProposalReview, Apply, Verify, CodeReview, and Recovery, including a clear Spanish summary, available affected/pending evidence, and option actions with their grounded consequences. Presentation SHALL NOT repeat a generic consequence as if it described each option, or expose internal technical text without explanatory context. When `recommended_answer_es` or `recommended_answer` is present, the PWA SHALL display it as an informational recommendation; it SHALL NOT submit, select, or treat the recommendation as operator authorization. During feasibility evaluation for the transition from `IMPLEMENTING` to `VERIFYING`, a discrepancy that only refines the description or execution detail of already-completed tasks SHALL be recorded as a non-blocking observation and SHALL NOT create a human gate when the only available action is an affirmative acknowledgement to proceed without a divergent technical or design alternative. A substantive architectural, contractual, critical-specification, or scope discrepancy SHALL remain blocking and SHALL present the current question with genuinely divergent alternatives when available.

#### Scenario: Drift gate identifies the changed tasks and shows their diff
- **GIVEN** a feasibility gate is raised because one or more OpenSpec task descriptions or scenarios changed after assessment
- **WHEN** the active gate payload is created
- **THEN** it identifies each affected task or scenario and presents the observed before/after diff
- **AND** its available options explain the action and operational consequence of each choice
- **AND** the exact native option response values and their authorization effects remain unchanged.

#### Scenario: Existing gate payload omits optional evidence fields
- **GIVEN** a current or historical gate payload has no `diff`, `affected_items`, or `option_explanations` field, or a field is null or empty
- **WHEN** the PWA renders the gate
- **THEN** the gate remains visible and usable without a null error
- **AND** existing question, options, and response behavior remain unchanged.

#### Scenario: Gate has no artifact diff or the diff is unavailable
- **GIVEN** a human gate is caused by a condition without changed proposal/task content, or its source diff cannot be observed
- **WHEN** the active gate payload is created
- **THEN** it identifies the actual blocking condition and relevant available evidence
- **AND** it explicitly says that no artifact diff applies or that the diff is unavailable
- **AND** it does not synthesize affected content or claim the gate is resolved.

#### Scenario: Operator selects an explained native option
- **GIVEN** a human gate presents native options with Spanish action/consequence explanations
- **WHEN** the operator selects an option
- **THEN** the system submits the original stable option response value
- **AND** the selected action has the same authorization and transition effect as the native option.

#### Scenario: Descriptive task refinement advances autonomously to verification
- **GIVEN** a candidate is `IMPLEMENTING` with all tasks complete
- **AND** the only observed change is descriptive or cosmetic detail about execution of a completed task
- **AND** the only offered action is an affirmative acknowledgement to proceed without a divergent technical alternative
- **WHEN** feasibility for `VERIFYING` is evaluated
- **THEN** the discrepancy is recorded as a non-blocking observation or diagnostic
- **AND** no `NEEDS_HUMAN` gate is created
- **AND** the coordinator advances the candidate directly to `VERIFYING`.

#### Scenario: Substantive requirement drift remains a human gate
- **GIVEN** a candidate changes or removes a critical requirement in `specs/` that is not covered by the original Request
- **WHEN** feasibility is evaluated
- **THEN** the system identifies the change as substantive scope drift
- **AND** keeps the candidate at a human gate with the current question and genuinely divergent available alternatives.

#### Scenario: All supported gate stages share one complete presentation contract
- **GIVEN** the current human gate belongs to Explore, Propose, ProposalReview, Apply, Verify, CodeReview, or Recovery
- **WHEN** the API projects the gate for the operator
- **THEN** the PWA receives the same Spanish summary, evidence, option-action, and option-consequence fields for each gate type
- **AND** the original workflow question and option response values remain available without alteration
- **AND** native options remain distinguishable from system-generated suggestions
- **AND** no option is described using an identical generic consequence that obscures its specific effect.

#### Scenario: Recommended answer is displayed without answering the gate
- **GIVEN** the current gate payload contains `recommended_answer_es` or `recommended_answer`
- **WHEN** the operator views `trabajo-actual`
- **THEN** the recommendation is clearly labeled as informational guidance
- **AND** it is not selected, copied into the response field, or submitted as authorization without an explicit operator action.

## ADDED Requirements

### Requirement: Operator can copy the complete current human gate
The PWA SHALL provide a `Copiar gate` action on the current gate in `trabajo-actual`. The copied plain-text summary SHALL include every available current value for project, Run and Request/Issue identity, stage, current question, summary/context, affected findings or items, available options and their consequences, and recommendation. It SHALL preserve the native option values and SHALL NOT invent missing information. The PWA SHALL give accessible success feedback after a successful clipboard write and clear failure feedback if the clipboard cannot be written; neither result SHALL resolve or otherwise mutate the gate.

#### Scenario: Copy current gate with full context
- **GIVEN** the current gate has project, Run/Request, stage, question, context, affected items, options with explanations, and a recommendation
- **WHEN** the operator selects `Copiar gate` and the browser accepts the clipboard write
- **THEN** the clipboard contains a readable plain-text summary with all of those values and each option's consequence
- **AND** the UI reports that the gate was copied
- **AND** the Run and gate response state remain unchanged.

#### Scenario: Copy a gate with optional fields missing
- **GIVEN** the current gate lacks one or more optional identifiers, findings, options, or recommendation
- **WHEN** the operator copies the gate
- **THEN** the summary includes all available gate information and does not fabricate absent values
- **AND** the current question and native response values remain unchanged.

#### Scenario: Clipboard write is unavailable or denied
- **GIVEN** the browser clipboard API is unavailable or denies the write
- **WHEN** the operator selects `Copiar gate`
- **THEN** the UI reports that copying failed and leaves the gate visible and unchanged.
