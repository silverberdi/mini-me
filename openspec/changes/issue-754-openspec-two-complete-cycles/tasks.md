# Tasks

## 1. Fixture and identity preflight

- [ ] 1.1 Define the focused private-fixture setup for two independent repositories, managed worktrees, PostgreSQL rows, native OpenSpec workflow paths and controlled executor identities; verify it rejects missing, mismatched or public fixture identities without writing to `silverberdi/mini-me`.
- [ ] 1.2 Add deterministic cleanup for only the Change-owned fixture runs, claims, attempts and worktrees; verify an interrupted rerun preserves unrelated project state and leaves no owned residue.
- [x] 1.3 Allow one native retry after a typed normalization capacity preflight failure only when persisted evidence proves no executor process was observed; verify an observed, message-only, or otherwise ambiguous external invocation remains fail-closed.
- [x] 1.4 Resolve configured model routes through the provider adapter registry while preserving separate harness, provider, model and workflow identities; require read-only observed capability for both selected model provider and OpenCode harness before dispatch, and verify unknown or unobserved routes fail closed.
- [x] 1.7 Pass the effective dispatch worktree and environment into OpenCode catalog discovery; verify a project-local context is accepted/rejected independently of the coordinator process context, including the negative case.
- [x] 1.8 Bind typed preflight recovery evidence to the external stage action's attempt and claim identity, and reserve that action before terminal event/claim settlement; verify foreign evidence stays fail-closed and a matching retry is idempotent.
- [ ] 1.5 Make global provider-health initialization idempotent when independent project workers discover the same provider concurrently; verify the losing initializer reloads the durable row without poisoning its transaction.
- [ ] 1.6 Permit the budget gateway to use HTTP only for an explicitly configured, non-paid OpenAI-compatible sandbox endpoint on loopback or `host.docker.internal`; verify remote HTTP remains rejected.

## 2. Overlap and FIFO evidence

- [ ] 2.1 Extend the focused PostgreSQL E2E harness in `tests/test_issue_754_two_complete_cycles.py` to start A with a held controlled executor, admit B through the real scheduler/dispatcher path, and assert observed timestamps prove `B.started_at < A.released_at` while both project claims remain independent.
- [ ] 2.2 Exercise two ordered requests per fixture project and assert each project's durable admission order is FIFO, no project has two effective executions, and A's wait/reobservation cannot reorder B; verify with `pytest -q tests/test_issue_754_two_complete_cycles.py::test_two_projects_overlap_and_preserve_fifo`.
- [ ] 2.3 Exercise the negative human-gate/deferred-pause case in the same focused file and assert B advances while A receives no new invocation or cancellation; verify with `pytest -q tests/test_issue_754_two_complete_cycles.py::test_waiting_project_does_not_block_ready_project`.

## 3. Native lifecycle and evidence

- [ ] 3.1 Drive the two fixture changes through the installed native Explore/Propose/Apply/Verify workflows with the controlled executor and assert each stage result, candidate SHA, effective model identity, attempt identity and timing are persisted; verify with the two named tests in `tests/test_issue_754_two_complete_cycles.py` and the exact OpenSpec strict validation command for this Change.
- [ ] 3.2 Produce a Change-scoped evidence record containing the exact candidate SHA, repository identities, run/attempt timeline, waits, FIFO assertions, negative-case result and observed remote lifecycle references; verify the record is generated only after all required observations exist and contains no secrets or fabricated cost.
