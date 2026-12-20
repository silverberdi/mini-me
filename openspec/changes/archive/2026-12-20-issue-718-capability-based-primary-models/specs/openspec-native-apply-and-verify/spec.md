## MODIFIED Requirements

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
