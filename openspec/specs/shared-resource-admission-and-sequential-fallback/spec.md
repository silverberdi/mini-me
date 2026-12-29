# shared-resource-admission-and-sequential-fallback Specification

## Purpose

Provides durable, observable admission limits only for explicitly shared resources while preserving existing project controls and FIFO order.

## Requirements

### Requirement: Explicit shared-resource capacity

The scheduler SHALL apply a shared capacity limit only when a project declares a non-empty shared resource identifier and a positive capacity. Projects without that configuration SHALL NOT be blocked by a shared-resource limit.

#### Scenario: Projects sharing one capacity-one resource
- **GIVEN** A and B declare resource `r1` with capacity one, C declares `r2` with capacity one, and A has the resource claim
- **WHEN** the scheduler evaluates the next stage for B and C
- **THEN** B remains durably waiting with resource `r1` and a reason identifying the full resource
- **AND** C can be admitted without waiting for A

#### Scenario: Releasing the resource preserves FIFO
- **GIVEN** A released `r1` and B has its oldest eligible issue ahead of B2
- **WHEN** the scheduler evaluates B again
- **THEN** B is admitted for its oldest eligible issue
- **AND** no later B issue is selected and no duplicate claim is created

#### Scenario: Missing resource configuration is not exhaustion
- **GIVEN** a project has no shared resource identifier or capacity
- **WHEN** another project uses a configured resource
- **THEN** the unconfigured project remains eligible and no quota-exhausted reason is recorded for it

### Requirement: Consistent shared-resource configuration

The authoritative project-policy write boundary SHALL give each resource identifier one explicit shared capacity. A conflicting write SHALL be rejected before mutation or commit with a legible diagnostic naming the resource and both capacities. Validation SHALL serialize concurrent writes for the same resource and SHALL NOT choose a minimum, maximum, global, or default capacity.

#### Scenario: Conflicting capacity is rejected in either write order
- **GIVEN** project A has saved resource `r1` with capacity one and project B has no resource configuration
- **WHEN** B attempts to save resource `r1` with capacity two, or the equivalent save is attempted in the opposite order
- **THEN** the second conflicting write is rejected before commit with a diagnostic naming `r1`, the existing capacity, and the requested capacity
- **AND** the first project's saved capacity and the rejected project's previous policy remain unchanged
- **AND** projects using another resource or no resource remain unaffected

#### Scenario: Concurrent conflicting saves have one authoritative winner
- **GIVEN** two projects concurrently attempt to save the same resource with different positive capacities
- **WHEN** both writes reach the authoritative project-policy boundary
- **THEN** one complete configuration commits and the other is rejected after serialized revalidation
- **AND** no persisted resource has two capacities
