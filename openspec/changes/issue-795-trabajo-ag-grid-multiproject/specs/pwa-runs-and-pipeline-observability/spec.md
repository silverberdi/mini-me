## MODIFIED Requirements

### Requirement: Orchestration Runs Table and Filtering
The system SHALL expose Trabajo as the sequence Último terminado → En ejecución → Siguiente trabajo with a themed AG Grid execution history across all projects sorted newest-first without a header project selector. The grid SHALL paginate at 10 rows per page, omit Run ID and Acción columns, and support filtering by Proyecto, Etapa, and Estado while preserving row navigation to Trabajo actual and never duplicating Backlog.

#### Scenario: Filter runs by NEEDS_HUMAN status
- **WHEN** the operator follows a human-attention link for a Run whose legacy status is NEEDS_HUMAN and whose current authority exposes an unresolved HUMAN_REQUIRED
- **THEN** the UI focuses that exact Run and its question in Trabajo actual, excluding unrelated Runs from the resolution context; the legacy label alone neither creates a gate nor restores the retired status-filter table in Trabajo.

#### Scenario: Inspect three moments
- **WHEN** last completed, current and next eligible work have verified sources
- **THEN** Trabajo shows those three moments with contextual links and evidence, and links current work to Trabajo actual.

#### Scenario: A moment is absent or blocked
- **WHEN** no verified last completed or next eligible Request exists, or the current Request is blocked
- **THEN** the corresponding moment explains the absence or block without inventing a result, choosing an alternative or admitting a new Request.

#### Scenario: Cargar ejecuciones de todos los proyectos sin selector superior
- **GIVEN** the operator navigates to Trabajo
- **WHEN** the page renders
- **THEN** no project selector is shown in the header
- **AND** the AG Grid displays runs from all projects sorted from most recent to oldest.

#### Scenario: Paginación y columnas del grid
- **GIVEN** more than 10 orchestration runs exist in history
- **WHEN** the AG Grid renders in Trabajo
- **THEN** it displays 10 rows per page with themed pagination controls
- **AND** omits the "Acción" and "Run ID" columns.

#### Scenario: Filtrar por proyecto, etapa y estado dentro de la tabla
- **GIVEN** runs across multiple projects, stages, and statuses
- **WHEN** the operator filters in the grid by Proyecto, Etapa, or Estado
- **THEN** the grid updates visible rows to match the active filters
- **AND** preserves the mini me visual theme across headers, rows, filters, and pagination.
