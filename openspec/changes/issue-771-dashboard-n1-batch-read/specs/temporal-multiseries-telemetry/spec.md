## ADDED Requirements

### Requirement: Batch loading for temporal telemetry dimensions
`TemporalMultiseriesTelemetryService` SHALL batch-load stage events, Watchdog actions, and `budget_ledger` entries per project/run set rather than querying `list_by_run` or `list_by_project` inside per-run loops, preserving identical series, points, exclusions, and decimal precision.

#### Scenario: Projecting all three dimensions avoids per-run repository loops
- **GIVEN** multiple runs across multiple projects with stage events, Watchdog actions, and settled ledger entries
- **WHEN** `autonomy`, `time`, and `cost` dimensions are projected
- **THEN** stage events, Watchdog actions, and ledger entries are loaded in bounded batch calls rather than once per run
- **AND** all projected points, values, and exclusion counts remain identical
