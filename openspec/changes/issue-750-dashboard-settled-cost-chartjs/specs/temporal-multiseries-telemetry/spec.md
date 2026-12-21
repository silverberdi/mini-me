## ADDED Requirements

### Requirement: Settled cost telemetry sums unique ledger entries without averaging
The `cost` temporal telemetry dimension SHALL aggregate unique settled `budget_ledger` charges in USD with decimal precision preserved until presentation, rather than averaging values or summing averages. It SHALL expose consistent range totals, selectable breakdown by project or effective provider/model, and run/stage/retry detail preserving period and project filters, without provider, model, executor, or project-name special cases.

#### Scenario: Period aggregation sums unique settled charges
- **GIVEN** multiple unique settled ledger charges within the same time bucket, including retry charges and failed or cancelled runs
- **WHEN** the system projects the `cost` dimension for that period
- **THEN** each bucket reports the exact decimal sum of unique settled charges in USD rather than an average
- **AND** no synthetic zero is emitted when no settled charge exists in scope
