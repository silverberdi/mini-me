# Proposal

## Why

The preserved #831 campaign proved that the scheduler selected only the active Agenda project, so Inventory was never admitted while Agenda was running. The current runtime already has the durable worker boundary; this change makes that boundary observable and regression-tested for the real scheduler entry point, while the QA fixture removes the tracked bytecode that prevented candidate freezing.

## What Changes

- Keep scheduler selection project-scoped and parallel: every authorized idle project is evaluated in the same sweep, while FIFO and one active issue per project remain unchanged.
- Add a focused real-entry regression proving A is admitted first, B is admitted after A is active, no project has two active runs, and a repeated sweep is idempotent.
- Remove only `src/__pycache__/agenda.cpython-314.pyc` from the Agenda QA fixture and add a narrow ignore rule so the native test/freeze path remains clean.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `durable-sequential-dispatch`: independent project admission must not be delayed by a long-running admission or provider execution in another project.

## Impact

Mini me scheduler selection and its focused PostgreSQL regression test are affected. The separate Agenda QA fixture changes only its tracked bytecode baseline and ignore rule. No provider, model, quota, production configuration, scheduler count, queue, or FIFO rule changes.
