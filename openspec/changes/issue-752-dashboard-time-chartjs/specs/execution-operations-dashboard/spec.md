## ADDED Requirements

### Requirement: Time dimension renders with Chart.js preserving exact parity
The Dashboard SHALL render `Tiempos de Entrega` (`time`) using the shared Chart.js 4 line component on Angular 18.2 without wrappers, preserving effective work, total elapsed time, and observed wait (`min`), filters, measure definitions, and partial-coverage notices. Missing periods SHALL remain `null` rather than zero or wait time, with no added percentiles or new aggregations, and Autonomy and Cost views SHALL remain unchanged.

#### Scenario: Parity with measured intervals and missing periods
- **GIVEN** the same controlled telemetry dataset with measured intervals and periods without evidence
- **WHEN** the Dashboard switches to `Tiempos de Entrega` rendered with Chart.js 4
- **THEN** the exact same values, series, periods, units (`min`), and coverage notices appear
- **AND** missing periods are neither converted to zero nor fabricated as wait time

#### Scenario: Selected time point stays stable without flicker on refresh
- **GIVEN** the `Tiempos de Entrega` Chart.js view is displayed with a selected data point
- **WHEN** the operator inspects via pointer, touch, or keyboard and the view refreshes while that point remains present
- **THEN** the Chart.js instance updates in place without flickering or losing the selected point detail
- **AND** an accessible textual alternative remains available
