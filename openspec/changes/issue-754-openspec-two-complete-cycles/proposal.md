# Proposal

## Why

Issue #753 established project-scoped durable dispatch and recovery evidence, but
explicitly left the product-level proof of two complete, overlapping OpenSpec
cycles for this change. The next decision requires observing the real lifecycle
through PR1 and documentary PR2, not inferring it from unit tests or a green CI
run.

## What Changes

- Add a focused, private end-to-end validation path for two independent test
  repositories using controlled executors and the existing dispatcher,
  scheduler, OpenSpec workflows, Git and GitHub adapters.
- Capture per-project/run/attempt timing, waits, stage outcomes, effective
  model identity and any observed settlement data without inventing cost data.
- Demonstrate that B advances while A is executing or waiting for a human
  decision, that each project retains FIFO, and that no second effective run is
  admitted within one project.
- Demonstrate both complete lifecycles through Explore, Apply, Verify, PR1,
  native Sync/Archive and PR2, including the negative paused/human-gate case.
- Keep the existing project-scoped dispatcher and rotation selector intact; do
  not add a queue, scheduler, UI, shared-resource quota, fallback policy or
  production activation.
- Close the existing evidence gap: OpenCode capability discovery must use the
  dispatch worktree and effective environment, and durable preflight recovery
  must match evidence to the exact stage action before one retry is allowed.
  Persist the external-action reservation in the same terminal transaction as
  the stage outcome.

## Capabilities

### New Capabilities

No new product capability. The implementation corrects the existing
`durable-sequential-dispatch` and OpenCode preflight paths so the behavior
already specified can be observed without accepting cross-attempt evidence.

### Modified Capabilities

No new capability spec is introduced. The existing specification already states
project-scoped FIFO, independent parallel progress, durable recovery and
negative exclusion cases; this Change makes their existing evidence boundary
effective for the real path. The historical
`sequential-project-rotation` requirement remains out of scope for this Issue;
its retirement is explicitly deferred to #798.

## Impact

- Focused E2E harness/tests and evidence under the existing private test
  environment.
- Existing dispatcher, scheduler, OpenSpec CLI/workflows and GitHub adapter are
  observed, not reimplemented.
- No production database, public URL, paid provider, production scheduler,
  deployment or remote issue closure is part of this Change.
- Because no spec-level behavior changes, this Change uses
  `skip_specs: true` and must not create a parallel delta specification.

## Review corrections

Durable recovery is fail-closed: an ambiguous external action can be retried
automatically only when typed capacity-preflight evidence also proves that no
executor process was observed. Error-message prefixes are not evidence. Native
OpenCode dispatch likewise requires read-only observed capability for both the
selected model provider and the OpenCode harness; configuration role lists and
ordinary-usage capacity do not grant dispatch permission.
