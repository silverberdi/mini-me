# Tasks

## 1. Worker boundary

- [x] 1.1 Extract the existing fresh-session orchestration construction into a small shared worker service, accepting an optional durable `target_run_id`, and verify API request execution still uses the same coordinator and closes the worker session.
- [x] 1.2 Route the scheduler's selected Run through the shared worker service instead of constructing `NativeOrchestrationCoordinator` in the scheduler transaction; verify no direct scheduler coordinator construction remains.
- [x] 1.3 Preserve explicit redacted worker outcomes and saved human-gate/resumable-stage behavior; verify exceptions, waits, and advances are observable without duplicating a Run or relaunching a completed delivery.

## 2. Focused verification

- [x] 2.1 Add a focused scheduler-to-worker boundary test with a controlled worker result and native workflow path assertion; verify the same Run ID and effective execution identity are passed through the shared worker.
- [ ] 2.2 Run the real scheduler-to-worker full-cycle proof against an isolated private project and PostgreSQL database; verification is blocked before external dispatch because no authorized non-paid executor with native OpenSpec capability was supplied.
