# Issue 753 — candidate evidence

## Identity

- Change: `issue-753-durable-sequential-dispatch`
- Implementation candidate SHA tested: `0dbfe1e154d6f41c1efb2f3dbe6663851b805c5a`
- Evidence attachment: this document is committed immediately after that implementation candidate; the immutable code/test target is the SHA above.
- Base: `origin/main` / `d0b023f3e96c78cdb844a54e66e500aff312196f`
- Branch: `request-issue-753-durable-sequential-dispatch`
- Repository state at test time: clean; branch was 19 commits ahead of `origin/main`.
- Database: private PostgreSQL test database obtained from the authorized test host; the connection value is intentionally not recorded here.
- Environment: local macOS worktree, Python `.venv`, local Uvicorn on `127.0.0.1:8000`, Chromium Playwright.

## Commands and results

All commands were executed from the candidate worktree. The database URL was injected through `MINIME_TEST_DATABASE_URL` from the authorized private test host and was not printed.

```text
openspec validate --type change --strict issue-753-durable-sequential-dispatch
Change 'issue-753-durable-sequential-dispatch' is valid

MINIME_TEST_DATABASE_URL=<redacted> .venv/bin/pytest -q \\
  tests/test_issue_753_durable_sequential_dispatch.py tests/test_run_cancellation_postgres_e2e.py
10 passed, 1 warning in 5.74s

MINIME_TEST_DATABASE_URL=<redacted> .venv/bin/pytest -q \\
  tests/test_issue_753_durable_sequential_dispatch.py tests/test_operator_gate_response_cli.py
14 passed, 1 warning in 5.27s

MINIME_TEST_DATABASE_URL=<redacted> MINIME_DATABASE_URL=<redacted> \
  PORT=8000 E2E_SERVER_CMD='.venv/bin/python -m uvicorn minime.api.app:app --host 127.0.0.1 --port 8000' \
  npm --prefix frontend run test:e2e -- e2e/run-event-reconnect.spec.ts
2 passed (18.4s)

git diff --check origin/main...HEAD
success
```

The focused PostgreSQL run exercised concurrent durable admission, fencing, pre-executor intent visibility, recovery after proven process absence, ambiguous external reconciliation, notification reconciliation, and the persisted current-work projection. The browser run exercised the local API/SSE server and authoritative UI refresh; its PostgreSQL listener emitted a reconnect warning and both tests recovered and passed.

## Source-to-evidence mapping

- API admission persists `local_process_identity()` in `src/minime/api/app.py:2565-2572`.
- CLI manual and scheduler admission persist `local_process_identity()` in `src/minime/cli/main.py:516-551` and `src/minime/cli/main.py:1282-1289`.
- Bootstrap delivery also persists process identity in `src/minime/services/durable_sequential_dispatch.py:545-553`.
- Recovery classifies persisted ownership and fails closed for `LIVE`/`UNKNOWN` in `src/minime/services/durable_sequential_dispatch.py`.
- Cancellation releases only the cancelled Run's dispatch claims and matching global capacity in `src/minime/services/run_cancellation_service.py` and `src/minime/services/durable_sequential_dispatch.py`.
- E2E fixture cleanup releases only its own Run claims before deleting test rows in `tests/realtime_run_e2e_fixture.py` and `tests/human_gate_ui_fixture.py`.
- The focused PostgreSQL and CLI tests verify recovery, successor attempt, fencing, projection effects, and manual-CLI lease propagation in `tests/test_issue_753_durable_sequential_dispatch.py` and `tests/test_operator_gate_response_cli.py`.

## Limits

This is local candidate evidence only. No push, PR, merge, deployment, scheduler restart, paid provider call, or remote issue closure was performed. The native Verify subprocess was attempted but did not inherit the private database environment; the exact focused checks above were therefore run directly in the parent worktree with the private test database and their outputs are recorded here.
