# OpenSpec Readiness Specification

## Purpose
Discover active OpenSpec work and enforce a structured Definition of Ready before any change becomes executable.

## Requirements

### Requirement: Active OpenSpec discovery
The system SHALL discover active OpenSpec changes and their standard artifacts for registered projects.

#### Scenario: Registered project contains an active change
- **GIVEN** a registered project with an OpenSpec directory
- **WHEN** the project contains an active change with standard artifacts
- **THEN** the change is discovered and associated with that registered project.

### Requirement: Structured readiness evaluation
The system SHALL evaluate readiness criteria and return structured unmet reasons rather than treating mere directory presence or unverified local metadata as READY, SHALL require remote GitHub Issue verification against the bound repository via the canonical GitHub App runtime identity, and SHALL require that the OpenSpec change passes strict validation (`openspec validate --strict --type change`) before being marked READY.

#### Scenario: Change is missing a readiness prerequisite
- **GIVEN** a discovered change that lacks a required binding or readiness criterion
- **WHEN** readiness is evaluated
- **THEN** the change is not marked READY
- **AND** a structured unmet reason identifies the blocking criterion.

#### Scenario: Remote Issue existence and ownership are verified
- **GIVEN** a discovered change with a durable ProjectBinding and bound Issue number
- **WHEN** readiness is evaluated
- **THEN** the system queries the GitHub App runtime adapter to verify the Issue exists in the bound repository
- **AND** readiness is granted only if remote verification succeeds.

#### Scenario: Nonexistent or mismatched Issue fails readiness
- **GIVEN** a change whose bound Issue does not exist remotely or belongs to a different repository
- **WHEN** readiness is evaluated
- **THEN** the change is marked NOT_READY with a structured unmet reason describing the Issue verification failure.

#### Scenario: OpenSpec strict validation fails
- **GIVEN** a discovered change whose OpenSpec artifacts fail `openspec validate --strict --type change`
- **WHEN** readiness is evaluated
- **THEN** the change is marked NOT_READY with a structured unmet reason containing the validation failure details
- **AND** the reason SHALL distinguish between missing artifacts, malformed artifacts, invalid capability references, and other validation error categories.

#### Scenario: OpenSpec strict validation passes
- **GIVEN** a discovered change whose OpenSpec artifacts pass `openspec validate --strict --type change` and all other readiness criteria are met
- **WHEN** readiness is evaluated
- **THEN** the change is marked READY.

#### Scenario: Artifact completeness is independent from strict validation
- **GIVEN** a change missing a required planning artifact
- **WHEN** readiness is evaluated
- **THEN** the existing artifact-completeness gate blocks readiness
- **AND** the canonical strict-validation result is reported truthfully without an artificial override.

### Requirement: Runtime state remains outside OpenSpec
The system SHALL NOT write provider quota, retry, process, scheduler or other mutable runtime status into OpenSpec artifacts.

#### Scenario: Runtime status changes
- **GIVEN** a discovered OpenSpec change
- **WHEN** mutable runtime state changes in mini me
- **THEN** that runtime state is persisted outside OpenSpec
- **AND** the OpenSpec artifacts remain unchanged by that runtime transition.

### Requirement: Only current roadmap work becomes executable
The system SHALL enforce policy that prevents later-roadmap work from becoming READY merely because its files exist.

#### Scenario: Future roadmap change exists on disk
- **GIVEN** a later-roadmap OpenSpec change is present in the repository
- **WHEN** readiness is evaluated while an earlier required stage remains active
- **THEN** the later change is not marked READY
- **AND** the readiness result identifies roadmap gating as the reason.

### Requirement: Readiness includes effective OpenSpec runtime evidence
La evaluación de readiness SHALL exigir evidencia del runtime efectivo de OpenSpec y Node del workspace, además de la identidad remota, completitud de artefactos y validación estricta ya existentes.

#### Scenario: Compatible workspace becomes ready
- **GIVEN** un Change con Issue remoto verificado, artefactos completos y validación estricta satisfactoria
- **WHEN** el workspace reporta OpenSpec 2.4.1, Node compatible e integraciones oficiales verificadas
- **THEN** el resultado puede marcarlo READY
- **AND** conserva las razones y evidencias estructurales de readiness existentes

#### Scenario: Runtime evidence is missing or incompatible
- **GIVEN** un Change cuyos artefactos son completos pero falta la identidad efectiva de CLI/Node o no cumple la versión fijada
- **WHEN** se evalúa readiness
- **THEN** el resultado es NOT_READY
- **AND** identifica la ausencia o incompatibilidad concreta sin convertir la mera presencia de archivos en readiness

### Requirement: Runtime diagnostics remain non-mutating
La observación de versión, ruta de CLI, Node e integraciones SHALL ser de solo lectura y SHALL NOT escribir estado mutable de runtime en los artefactos OpenSpec ni alterar el workspace inspeccionado.

#### Scenario: Diagnostic observes an existing workspace
- **GIVEN** un workspace con un Change activo
- **WHEN** se solicita su diagnóstico de compatibilidad
- **THEN** se expone evidencia estructurada sin modificar proposal, specs, design, tasks ni archivos de integración
