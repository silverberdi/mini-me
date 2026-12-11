## 1. Intervention evidence and autonomy classification

- [x] 1.1 Trace current persisted stage, gate, operator-action, and SRE evidence producers and telemetry consumers; identify the authoritative Run-linked facts and any unsupported inference paths in the Change design.
- [x] 1.2 Update the autonomy projection so required governance authorization is counted separately outside the eligible-stage denominator, technical rescue is non-autonomous for the affected stage, and successful deterministic SRE recovery remains autonomous.
- [x] 1.3 Exclude ambiguous or incomplete intervention evidence from trusted autonomy aggregates and expose source-coverage limitations for out-of-band interventions without claiming they did not occur.

## 2. Canonical temporal measurements

- [x] 2.1 Persist explicit, Run-linked evidence for effective-work intervals and observed wait intervals, including human-gate waits; use verified Run start/completion timestamps for elapsed duration and preserve existing event history.
- [x] 2.2 Consolidate temporal, efficiency, and Request duration projections on one evidence-based calculation; remove fallback between semantically different durations and residual-as-wait inference.
- [x] 2.3 Expose effective-work, total-elapsed, and observed-wait series with units, sources, coverage quality, and eligible Run counts; keep human-gate wait identifiable and exclude incompatible or incomplete observations from comparable aggregates.
- [x] 2.4 Update the Dashboard time dimension to render and independently toggle the three measures, with explicit no-data and incomplete-coverage states and no change to Trabajo Actual behavior.

## 3. Historical boundary and focused proof

- [x] 3.1 Establish the comparable-series baseline from the first completed Run with contract-complete persisted evidence; reproject older Runs read-only only where existing evidence proves the same definitions and preserve all other history as unverified/incomparable.
- [x] 3.2 Add focused backend and PostgreSQL-backed API coverage for required gates, technical rescues, autonomous recovery, interval classification, incompatible sources, no-data, and read-only historical handling; run `pytest tests/test_temporal_multiseries_telemetry.py tests/test_efficiency_telemetry.py tests/test_human_gate_projection.py tests/test_temporal_multiseries_telemetry_postgres_e2e.py`.
- [x] 3.3 Verify the Dashboard temporal interaction and displayed provenance against the served application with `npm --prefix frontend run test:e2e -- dashboard-temporal-telemetry.spec.ts`.
