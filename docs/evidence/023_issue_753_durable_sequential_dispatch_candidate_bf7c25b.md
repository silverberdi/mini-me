# Issue 753 — candidate evidence

## Identity

- Change: `issue-753-durable-sequential-dispatch`
- Implementation candidate SHA tested: `271a3cb0634a180f30df369d7e4a685b7374f529`
- Evidence attachment: this document records the immutable code/test target above.
- Base: `origin/main` / `f0bfe09bd8d438dcce51cd9b818699ca99438dfa`
- Branch: `request-issue-753-durable-sequential-dispatch`
- Repository state at implementation test time: clean; candidate was rebased on `origin/main` before Apply.
- Database: disposable local PostgreSQL 16 sandbox in Docker; the connection value is intentionally not recorded here.
- Environment: local macOS worktree, Python `.venv`; no public URL, deployment, scheduler restart or paid provider call.

## Commands and results

All commands were executed from the candidate worktree. The database URL was injected through `MINIME_TEST_DATABASE_URL` and was not printed.

```text
openspec validate --type change --strict issue-753-durable-sequential-dispatch
Change 'issue-753-durable-sequential-dispatch' is valid

MINIME_DATABASE_URL=<redacted> .venv/bin/alembic upgrade head
success on PostgreSQL 16 sandbox

MINIME_TEST_DATABASE_URL=<redacted> MINIME_DATABASE_URL=<redacted> .venv/bin/pytest -q tests/test_human_gate_current_payload_postgres_e2e.py::test_reconciliation_rediscovers_retry_and_delivers_without_injected_lease
1 passed, 1 warning in 1.95s

MINIME_TEST_DATABASE_URL=<redacted> MINIME_DATABASE_URL=<redacted> .venv/bin/pytest -q tests/test_human_gate_current_payload_postgres_e2e.py tests/test_issue_753_durable_sequential_dispatch.py
28 passed, 1 warning in 7.17s

git diff --check origin/main...HEAD
success
```

The focused PostgreSQL run exercised same-project exclusion, independent project parallel admission where A starts and creates B before the next scheduler sweep, stable FIFO identity across stage/generation/candidate changes, scheduler selection of idle projects beside active projects, and a separate PostgreSQL session holding A's claim while `SKIP LOCKED` lets B recover and dispatch. It also exercised real scheduler dispatch of a recovered RETRY to an independent worker with the result persisted as `COMPLETED`, plus a recreated API worker using only persisted state: the native worker path and `StageDelivery` performed closure while only the external executor was controlled. The run covers recovery across a live project, recovery of B while A has an ambiguous external effect, fencing, pre-executor intent visibility, recovery after proven process absence, ambiguous external reconciliation, notification reconciliation, persisted current-work projection, scheduler-only exclusion of `DOC_CLOSING`, and a real API `POST` that returns `WAIT`, loses the notification, is reconciled after restart, and consumes the accepted response exactly once. Negative coverage includes stale gate/candidate rejection, owner-late no-write, ambiguous external effect no-replay, and no generic executor re-entry from a watchdog observation.

The final candidate additionally proves the remaining review criterion in `tests/test_human_gate_current_payload_postgres_e2e.py::test_reconciliation_rediscovers_retry_and_delivers_without_injected_lease`: an accepted RETRY is persisted, the notification is absent, the real API reconciliation loop creates the durable claim, the real worker and coordinator invoke only the controlled external executor, the terminal coordinator result is persisted on the RETRY action, and a second reconciliation performs no invocation or overwrite.

## Source-to-evidence mapping

- API admission persists `local_process_identity()` in `src/minime/api/app.py:2565-2572`.
- CLI manual and scheduler admission persist `local_process_identity()` in `src/minime/cli/main.py:516-551` and `src/minime/cli/main.py:1282-1289`.
- Bootstrap delivery also persists process identity in `src/minime/services/durable_sequential_dispatch.py:545-553`.
- Recovery classifies persisted ownership and fails closed for `LIVE`/`UNKNOWN` in `src/minime/services/durable_sequential_dispatch.py`.
- Cancellation releases only the cancelled Run's project-scoped dispatch claims in `src/minime/services/run_cancellation_service.py` and `src/minime/services/durable_sequential_dispatch.py`.
- E2E fixture cleanup releases only its own Run claims before deleting test rows in `tests/realtime_run_e2e_fixture.py` and `tests/human_gate_ui_fixture.py`.
- The focused PostgreSQL test verifies recovery, successor attempt, fencing, projection effects, cross-project admission, a held-claim lock, and manual-gate lease propagation in `tests/test_issue_753_durable_sequential_dispatch.py`.
- The lost-notification recovery path and result persistence are covered by `tests/test_human_gate_current_payload_postgres_e2e.py:724-891`.

## Limits

This is local candidate evidence only. The reconciliation/restart behavior is exercised by recreating the scheduler/API persistence path against disposable PostgreSQL; no production scheduler was activated. Before any future activation, the preflight must inspect active Runs and unreleased durable claims, identify inherited owners/process identities, and drain or explicitly resolve those claims before enabling delivery; that production preflight was not run here because activation is out of scope. No deployment, paid provider call, or remote issue closure was performed. Full product cycles (#754), shared-resource quotas and configurable fallback (#798), and production deployment remain outside this Change and unverified here. The installed CLI has no `openspec verify` subcommand; the native strict validation command above passed against the candidate SHA.
