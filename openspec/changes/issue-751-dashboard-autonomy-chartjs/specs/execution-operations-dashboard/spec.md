## ADDED Requirements

### Requirement: Autonomy dimension renders with Chart.js preserving exact parity
The Dashboard SHALL render the `Calidad / Autonomía` dimension using the shared Chart.js 4 base directly on Angular 18.2 without wrappers, preserving exact percentage values (0–100%), global and per-project series, partial-coverage notices, series isolation/restore controls, and the autonomy outcome summary. Missing periods SHALL remain unplotted (`null`) rather than zero or verdicts, and Time and Cost views SHALL remain unchanged.

#### Scenario: Parity with autonomous recovery, recorded intervention, and missing period
- **GIVEN** the same controlled telemetry dataset containing autonomous recovery, a recorded intervention, and a period without evidence
- **WHEN** the Dashboard switches to `Calidad / Autonomía` rendered with Chart.js 4
- **THEN** the exact same percentages, global/project series, partial-coverage warning, and autonomy outcome summary appear
- **AND** missing periods are neither converted to zero nor reinterpreted as verdicts

#### Scenario: Selected point stays stable without flicker on refresh
- **GIVEN** the `Calidad / Autonomía` Chart.js view is displayed with a selected data point
- **WHEN** the operator inspects via pointer, touch, or keyboard and the view refreshes while that point remains present
- **THEN** the Chart.js instance updates in place without flickering or losing the selected point detail
- **AND** an accessible textual alternative remains available
