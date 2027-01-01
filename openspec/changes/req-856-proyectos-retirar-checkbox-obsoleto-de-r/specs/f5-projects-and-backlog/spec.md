# Spec Delta

## ADDED Requirements

### Requirement: Proyectos omits the obsolete global rotation selector
The Proyectos header SHALL omit the obsolete global rotation checkbox and literal while retaining project creation, the AG Grid, the project detail modal, and the per-project `Activo` control. Rendering the view SHALL NOT call the retired global rotation endpoint.

#### Scenario: Header renders without global rotation
- **GIVEN** an authenticated operator opens Proyectos Administrados
- **WHEN** the header is rendered
- **THEN** `Rotación automática` and its checkbox are absent
- **AND** `+ Nuevo Proyecto`, the table, and project detail remain available
- **AND** no request is made to `/api/v1/system/rotation`

#### Scenario: Per-project activation remains independent
- **GIVEN** A and B are authorized or paused projects with persisted histories
- **WHEN** the operator activates or pauses A through `Activo`
- **THEN** only A's authorization and effective pause change according to the existing contract
- **AND** B, any active run, and the global safety pause are unchanged
