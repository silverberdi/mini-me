# Design

The test configures two private authorized projects against an isolated
PostgreSQL database and invokes the real `scheduler_run_cmd`. Each project has
its own managed repository root and an external controlled CLI command. The
command records operation, run identity, effective account identity, worktree,
and candidate marker in the project-local worktree.

The A executor waits after Apply dispatch. The PostgreSQL observer waits until
B has completed native Apply and Verify, then releases A. A second scenario
makes B Verify fail and asserts A's Run, worktree, candidate, executor
identity, and evidence remain unchanged. Assertions read through fresh
PostgreSQL sessions and stage-invocation events; no Run or transition is
seeded by the test.
