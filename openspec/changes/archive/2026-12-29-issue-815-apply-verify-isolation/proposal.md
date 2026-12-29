# Issue 815 — Apply y Verify nativos con aislamiento por Run

## Intent

Add one private PostgreSQL-backed scheduler E2E that exercises the existing
admission, durable dispatcher, worker, native OpenSpec Apply/Verify runner, and
managed worktree path for two authorized projects.

The proof must observe external CLI launches and durable PostgreSQL evidence.
It must show that project B can complete Apply and Verify while project A is
blocked inside its external Apply, then allow A to complete. A controlled local
CLI is used only as the external executor; it does not write Run transitions or
call the dispatcher directly.

## Scope

- Reuse the scheduler and durable dispatcher already used by Issues 816 and 818.
- Reuse the effective-account identity observation and Apply/Verify binding
  already covered by Issue 823.
- Add no queue, scheduler, OpenSpec implementation, migration, or production
  configuration.
- Keep the issue disabled and leave document closure outside this Change.
