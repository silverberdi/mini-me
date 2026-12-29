# Proposal

## Why

The #831 campaign recorded a provider-capacity rejection that occurred before any CLI or external effect as `AMBIGUOUS`. That stale classification retained the dispatch claim and prevented the native scheduler from safely resuming the same Run after capacity was restored.

## What Changes

- Classify a proven pre-dispatch capacity refusal as a failed, retryable stage attempt.
- Close the stage invocation and external dispatch claim durably before returning the capacity wait result.
- Preserve fail-closed ambiguity for failures that occur after an external invocation may have started.
- Add regression coverage proving the scheduler can recover the same Run without replaying an external effect.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `durable-sequential-dispatch`: proven pre-dispatch capacity failures are resolved failures and may be retried through the existing Run-bound recovery path.

## Impact

The change is limited to `NativeOrchestrationCoordinator` dispatch finalization and focused tests. It does not add a queue, scheduler, provider, model, or bypass of the durable dispatcher.
