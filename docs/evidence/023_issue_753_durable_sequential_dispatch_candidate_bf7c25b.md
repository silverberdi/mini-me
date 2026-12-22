# Issue 753 — candidate evidence

## Identity

- Change: `issue-753-durable-sequential-dispatch`
- Implementation candidate SHA tested: `35218fae5446d242983798be20f708962b53f1b6`
- Evidence attachment: this document records the immutable code/test target above.
- Base: `origin/main` / `6ab2bedb`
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

MINIME_TEST_DATABASE_URL=<redacted> .venv/bin/pytest -q tests/test_issue_753_durable_sequential_dispatch.py tests/test_watchdog_postgres_e2e.py::test_scheduler_does_not_diagnose_or_mutate_a_progressing_run tests/test_human_gate_current_payload_postgres_e2e.py::test_doc_closing_gate_api_acceptance_is_consumed_once_by_scheduler
18 passed, 1 warning in 4.05s

git diff --check origin/main...HEAD
success
```

The focused PostgreSQL run exercised same-project exclusion, independent project parallel admission, stable FIFO re-observation, scheduler selection of idle projects beside active projects, real scheduler dispatch of a recovered retry to an independent worker, recovery across a live project, recovery of B while A has an ambiguous external effect, fencing, pre-executor intent visibility, recovery after proven process absence, ambiguous external reconciliation, notification reconciliation, persisted current-work projection, scheduler-only exclusion of `DOC_CLOSING`, and accepted manual-gate recovery exactly once with stale-candidate rejection.

## Source-to-evidence mapping

- API admission persists `local_process_identity()` in `src/minime/api/app.py:2565-2572`.
- CLI manual and scheduler admission persist `local_process_identity()` in `src/minime/cli/main.py:516-551` and `src/minime/cli/main.py:1282-1289`.
- Bootstrap delivery also persists process identity in `src/minime/services/durable_sequential_dispatch.py:545-553`.
- Recovery classifies persisted ownership and fails closed for `LIVE`/`UNKNOWN` in `src/minime/services/durable_sequential_dispatch.py`.
- Cancellation releases only the cancelled Run's project-scoped dispatch claims in `src/minime/services/run_cancellation_service.py` and `src/minime/services/durable_sequential_dispatch.py`.
- E2E fixture cleanup releases only its own Run claims before deleting test rows in `tests/realtime_run_e2e_fixture.py` and `tests/human_gate_ui_fixture.py`.
- The focused PostgreSQL test verifies recovery, successor attempt, fencing, projection effects, cross-project admission, and manual-gate lease propagation in `tests/test_issue_753_durable_sequential_dispatch.py`.

## Limits

This is local candidate evidence only. No deployment, scheduler restart, paid provider call, or remote issue closure was performed. The installed CLI has no `openspec verify` subcommand; the native strict validation command above passed against the candidate SHA.
