# Spec Delta

## MODIFIED Requirements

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

#### Scenario: Completed-task description refinement does not create an affirmative gate
- **GIVEN** Apply completed all tasks and changed only descriptive execution details in `tasks.md`
- **AND** feasibility finds no architectural, contractual, critical-specification, or scope divergence
- **AND** the only possible operator action would be to acknowledge proceeding to Verify
- **WHEN** the coordinator evaluates Verify readiness
- **THEN** it records the refinement as a non-blocking diagnostic
- **AND** invokes native Verify directly without creating `human_gate = NEEDS_HUMAN`.

#### Scenario: Substantive drift prevents autonomous Verify dispatch
- **GIVEN** the candidate modifies or removes a critical requirement in `specs/` outside the original Request
- **WHEN** feasibility evaluates Verify readiness
- **THEN** it identifies substantive scope drift
- **AND** presents the current human question with divergent alternatives
- **AND** does not dispatch Verify until the applicable human decision is accepted.
