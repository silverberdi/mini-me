# Tasks

## 1. Scheduler regression

- [ ] 1.1 Confirm the preserved root cause from `50ea05c` and document the current native entry point with `git blame` and focused scheduler tests.
- [ ] 1.2 Add or adapt the focused PostgreSQL regression so the real scheduler entry admits A first and B while A remains active, and verify the controlled boundary observes no external CLI invocation.
- [ ] 1.3 Verify per-project exclusion, FIFO, and repeated-sweep idempotency with the same regression command and a separate PostgreSQL read session.

## 2. Fixture hygiene

- [ ] 2.1 On a new Agenda QA branch, remove only the tracked bytecode introduced by `823c3e5`, add the narrow ignore rule, and verify no other tracked file changes.
- [ ] 2.2 Run the fixture's native focused suite with its freeze strategy and verify the candidate worktree is clean without expanding any allowlist.

## 3. Delivery evidence

- [ ] 3.1 Validate this OpenSpec Change strictly and record the exact candidate SHA, focused commands, sanitized admission evidence, and separate fixture PR/CI links.
