# Design

`AgentRunner.run` raises `CapacityExhaustedError` during the preflight at the start of `_run_native_dispatch`'s `work` callback. The existing broad exception handler treated every exception as an ambiguous external dispatch and left the action unrecoverable, even though the process-start observer proves the CLI was never started.

The handler will special-case `CapacityExhaustedError`, call the existing `_close_preflight_failed_invocation` helper, finish the dispatch with `FAILED`, and re-raise the same typed exception. The outer coordinator will return its normal capacity-wait outcome while the durable action remains a proven failure. The generic exception path remains unchanged and continues to mark post-dispatch failures ambiguous.

The regression test exercises the native dispatch boundary with a controlled runner that raises `CapacityExhaustedError` before launch, then asserts the stage event, action status, claim release, and absence of a CLI launch. A separate existing ambiguity test remains unchanged.
