## MODIFIED Requirements

### Requirement: Cross-project improvement feed
The system SHALL provide an authenticated `Mejora Continua` view at `/mejora-continua` over persisted Watchdog suggestions, separating `Pendientes` and `Gestionadas` (`Copiada como borrador` / `Descartada`) in tabs, consolidating repeated entries sharing project, root cause, affected component, and status into one row with occurrence count inside a themed AG Grid paginated at 10 rows, and opening full details in an accessible modal. `/api/v1/admin/watchdog/diagnoses` SHALL continue returning persisted evidence-backed suggestions with status `pending`, `converted`, or `discarded`.

#### Scenario: Browse and filter suggestions
- **WHEN** the operator opens `/mejora-continua` and switches between `Pendientes` and `Gestionadas` or filters by project
- **THEN** the AG Grid shows only matching persisted groups with occurrence count, status badge, and latest observation
- **AND** an empty result is shown as empty rather than populated with inferred patterns

#### Scenario: Show recurrent patterns
- **WHEN** multiple persisted suggestions have the same project, root-cause classification, affected component, and status
- **THEN** the feed consolidates them into one row showing the actual occurrence count and lists all linked source runs in the detail modal
- **AND** it does not claim a pattern from missing or ambiguous evidence

#### Scenario: Persisted pending diagnosis appears in administration
- **WHEN** an authorized operator requests `/api/v1/admin/watchdog/diagnoses` after Watchdog has persisted a diagnosis with an improvement suggestion
- **THEN** the response includes the diagnosis, its source event and transition or intervention identity, the suggestion, and status `pending`
- **AND** the same persisted suggestion is available to `/mejora-continua`
