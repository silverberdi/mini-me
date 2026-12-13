## ADDED Requirements

### Requirement: Optional Project Test Environment Configuration for Post-PR1 E2E Gate
The system SHALL allow operators to configure optionally, both at project creation and on subsequent configuration updates, whether the project has a test environment that publishes a verifiable post-PR1 E2E check (`deployment_preview.enabled`, defaulting to `false`). When enabled, the system SHALL resolve the required check name from the project's explicit `e2e_check_name` or default to `e2e-staging` when omitted, and SHALL expose this configuration in project read payloads without requiring deployment credentials or infrastructure provisioning inside mini me.

#### Scenario: Create or update project with test environment enabled using default check name
- **WHEN** an authenticated operator creates or updates a project with `deployment_preview.enabled = true` and omits `e2e_check_name`
- **THEN** mini me persists the test environment configuration with `enabled = true` and default check name `e2e-staging`
- **AND** returns that configuration in the project payload.

#### Scenario: Create or update project with custom post-PR1 E2E check name
- **WHEN** an authenticated operator sets `deployment_preview.enabled = true` and provides `e2e_check_name` (such as `deploy-and-e2e`)
- **THEN** mini me persists and returns that exact required check name for post-PR1 E2E verification.

#### Scenario: Project without test environment preserves default disabled state
- **WHEN** an authenticated operator creates or updates a project without enabling `deployment_preview`
- **THEN** mini me persists `deployment_preview.enabled = false`
- **AND** does not require any test environment or check configuration.
