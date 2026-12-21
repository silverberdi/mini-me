## ADDED Requirements

### Requirement: Reconcilable settled cost stacked view with Chart.js
The Dashboard SHALL render settled ledger cost in USD using a shared Chart.js 4 component with stacked period bars, selectable breakdown by project OR effective provider/model (never both summed together), range total, and per-run/stage/retry detail. Charges from failed or cancelled runs SHALL be included, and unattributed charges SHALL appear under «Sin atribuir» without being confused with zero or missing data. Unmigrated views SHALL remain unchanged.

#### Scenario: Reconcile spend without duplicating charges
- **GIVEN** a ledger containing two projects, two effective models, a billed retry, a failed run with a charge, an explicit zero entry, and a charge without an attributable stage
- **WHEN** the operator filters the period and compares the stacked bars with the detail view
- **THEN** the range total, selected breakdown, and detail sum equal the unique settled ledger charges in scope
- **AND** unattributed amounts remain visible under «Sin atribuir» without being confused with zero or missing data

#### Scenario: Inspect without flicker on refresh
- **GIVEN** the Dashboard cost panel is rendered with controlled test data and a selected data point
- **WHEN** the operator inspects via pointer, touch, or keyboard and a background data refresh occurs
- **THEN** the Chart.js instance updates in place without flickering or losing the active selection while that point remains present
- **AND** an accessible textual alternative remains available and unmigrated Time and Quality views stay unchanged
