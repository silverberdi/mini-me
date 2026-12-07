## Context

See `proposal.md` and the modified `temporal-multiseries-telemetry` requirements. The current temporal projection in `src/minime/services/temporal_multiseries_telemetry_service.py` falls through from event `duration_ms` to `active_machine_duration_ms` to `stage_duration_ms`, then to active job-attempt durations; it excludes only events recognized as human/gate waits. `EfficiencyTelemetryService` separately derives elapsed time from Run timestamps, stage time from `stage_duration_ms`, and assigns any positive residual to idle/wait. `ProjectionService` reads a third source, `stop_details.duration_ms`. Stage invocation terminal events already persist monotonic `duration_ms`; the event ledger, resolved gate details, operator action records, and Watchdog/SRE events provide existing sources for classifying interventions. Current out-of-band help is not guaranteed to be linked to a Run.

## Goals / Non-Goals

**Goals:**
- Establish one evidence-based definition and projection path for autonomy and Run time metrics.
- Keep required governance authorization distinct from technical rescue, and distinguish both from successful autonomous SRE recovery.
- Expose effective work, total elapsed time, and observed waits as separate time measures with source coverage, units, and eligible sample counts.
- Preserve existing event history and identify a trustworthy measurement baseline without inventing retrospective observations.

**Non-Goals:**
- Delete, rewrite, or fabricate historical event or action records.
- Infer absence of out-of-band assistance when no authorized source records it, or add a new manual capture channel without an explicit requirement.
- Change the broader Dashboard composition or unrelated delivery, cost, provider-selection, or Watchdog policy.
- Use production deployment or an operator's visual approval as a substitute for local verification.

## Decisions

1. **Use the existing durable Run evidence as the authority.** Reuse the orchestration-stage event ledger, operator-action records, resolved-gate facts, and SRE intervention events. Do not add a parallel metrics table or copy GitHub history into PostgreSQL. Add or normalize event evidence only where the source inventory proves a required interval or intervention fact is currently missing; use existing JSON evidence fields unless a migration is demonstrated as necessary.

2. **Classify governance gates outside the autonomy denominator.** A required scope/proposal authorization is an operator authority boundary, not an execution rescue; report it separately and exclude that gate stage from eligible autonomous-stage proportions. A human or other-agent action that resolves a technical block is a rescue and makes its affected stage non-autonomous. A successful allowed SRE playbook without operator action remains autonomous and is separately reported. This replaces the current behavior that treats every human-gate response as non-autonomous.

3. **Use explicit interval semantics for all time values.** Effective work is the sum of explicitly recorded active processing intervals for agent invocations and deterministic checks/reviews that the implementation can prove; observed waits come only from explicitly recorded wait intervals, with human-gate wait retained as a category. Total elapsed time is the verified interval between Run start and completion. Do not fall back between semantically different duration fields, infer wait as `total - accounted`, or count an unknown stage duration as active work. If required categories or their coverage cannot be proven, mark the Run or point incomplete/unverified instead of manufacturing a value. Preserve the current mean of eligible Run observations within a bucket, with the eligible sample count visible; do not combine points with incompatible interval sources or definitions.

4. **Make the time measures separately identifiable within the existing time projection.** Preserve the existing temporal API entry for the time dimension and the Dashboard's project/Global identity and interaction pattern. Represent effective, elapsed, and wait values as independently identifiable series, including per-point units, source coverage, quality, and eligible Run count. Keep waiting-by-gate classification available as evidence for the wait measure. Route efficiency and Request time projections through the same canonical calculation or remove the conflicting source path after confirming all consumers.

5. **Establish the baseline from evidence, not a destructive reset or an invented date.** A measure becomes comparable at its first completed Run whose persisted evidence meets that measure's complete contract; expose that observation time and coverage. Reproject older Runs read-only under the same definitions only when their evidence is conclusive. Leave other records intact and exclude them from trusted aggregates as unverified/incomplete/incomparable. Where the product cannot observe an external rescue, disclose that limitation and do not infer a clean autonomous outcome from absence of an internal event.

6. **Validate at the narrowest real integration boundary.** Cover classification, interval selection, mismatched coverage, no-data, and baseline behavior in focused telemetry tests; exercise persisted evidence through the relevant PostgreSQL path and the Dashboard time-series behavior in the scoped Playwright spec. Keep checks limited to this capability.

## Risks / Trade-offs

- **Historical event fields have mixed semantics** → Admit only explicitly classified intervals to the trusted series; retain old values as historical/incomparable when their meaning is unclear.
- **Out-of-band rescue has no guaranteed Run binding** → Report the coverage limitation; do not claim “no intervention” from missing records.
- **More time lines can have different eligible sample counts** → Expose source coverage and counts per point, and only aggregate compatible Runs for each measure.
- **Existing cached efficiency summaries can disagree with the canonical projection** → Identify their consumers and update or retire the conflicting projection path in the same Change; do not mutate immutable source events.

## Migration Plan

No destructive data cleanup is planned. Prefer reprojecting from immutable event/action evidence and adding only the minimal event evidence required for future Runs. If the Apply inventory proves a schema migration is necessary, use a backward-compatible Alembic migration with a safe rollback path and preserve existing rows. The trusted series begins at the first Run with complete evidence under the new contract; historical Runs are included only when evidence supports the same semantics. Deployment remains the project's CI/CD responsibility.
