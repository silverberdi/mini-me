## ADDED Requirements

### Requirement: Request-scoped batch reads for Dashboard overview without cross-request cache
The Dashboard overview read path SHALL preload or reuse project, run, job, reservation, ledger, stage-event, and Watchdog-action reads within a single request scope instead of issuing repeated per-project or per-run queries in loops. It SHALL NOT cache projection state across separate requests, and SHALL produce identical `cost`, `settled_cost`, and `temporal_telemetry` outputs.

#### Scenario: Dashboard overview produces identical outputs without N+1 queries
- **GIVEN** an instrumented unit of work with multiple projects, runs, stage events, Watchdog actions, and `budget_ledger` entries
- **WHEN** the Dashboard overview is projected for all dimensions and `settled_cost`
- **THEN** `cost`, `settled_cost`, and `temporal_telemetry` (`autonomy`, `time`, `cost`) match the exact baseline output
- **AND** no per-run `list_by_run` or repeated per-run `list_by_project` loop queries occur

#### Scenario: Subsequent request observes newly committed data without stale cache
- **GIVEN** a first Dashboard overview request has completed
- **WHEN** a new run or `budget_ledger` entry is committed before a second Dashboard overview request
- **THEN** the second request reads fresh authoritative state and reflects the newly committed data immediately
