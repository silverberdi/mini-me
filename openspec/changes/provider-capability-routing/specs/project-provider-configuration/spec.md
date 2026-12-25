# Spec Delta

## MODIFIED Requirements

### Requirement: Stage-compatible primary profile validation
The system SHALL accept a thinking or execution profile when its configured integration and effective model are verified as available, authorized, and capable of that stage, without requiring the integration or model to appear in a fixed vendor allowlist. The fallback role SHALL remain distinct from primary role assignments. The system SHALL reject incompatible profiles on save with a stage-specific reason.

#### Scenario: OpenCode model is a valid primary
- **GIVEN** an authorized OpenCode integration exposes MiniMax M4 through OpenRouter and its verified capabilities include the configured stage
- **WHEN** an operator saves it as the thinking or execution primary
- **THEN** the profile is accepted without adding OpenRouter or MiniMax to a policy allowlist

#### Scenario: API catalog entry lacks execution capability
- **GIVEN** a model appears in the catalog but its integration has no verified tools or editing capability for Apply
- **WHEN** the model is saved as the execution primary
- **THEN** the profile is rejected with the missing execution capability identified

#### Scenario: Valid Codex and Antigravity profiles remain accepted
- **GIVEN** an existing Codex or Antigravity profile is authorized and verified for its configured stage
- **WHEN** the operator saves it
- **THEN** it remains valid with the same effective role and behavior

#### Scenario: Second compatible model uses the same policy
- **GIVEN** the same authorized integration exposes a second distinct model with verified capability for the configured stage
- **WHEN** the operator configures and runs the model in an isolated candidate
- **THEN** it is evaluated by the same eligibility policy and completes without a model-name exception or policy-code change

#### Scenario: Authorized configured provider is accepted by common capability evidence
- **GIVEN** a project authorizes a configured provider and its role, file-edit, CLI invocation, and model evidence are valid
- **WHEN** the provider is selected for an execution stage
- **THEN** the profile is accepted regardless of provider brand

#### Scenario: Unauthorized or incapable provider is rejected
- **GIVEN** a provider is not authorized by the project or lacks explicit capability evidence
- **WHEN** it is selected for an execution stage
- **THEN** validation rejects it with the authorization or missing-capability reason before dispatch

#### Scenario: Apply and Verify retain one exact executor identity
- **GIVEN** a configured execution profile has explicit evidence for provider, harness, model, route, account, and native Apply and Verify operations
- **WHEN** Apply and then Verify are resolved
- **THEN** both stages retain the same effective executor identity, while REVIEW remains a separate read-only role
