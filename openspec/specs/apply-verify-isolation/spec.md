# apply-verify-isolation Specification

## Purpose

Garantizar que el scheduler ejecute Apply y Verify nativos en paralelo entre proyectos autorizados manteniendo aislamiento por Run en identidad de ejecutor, worktree, candidato y evidencia de etapa.

## Requirements

### Requirement: Scheduler preserves concurrent native Apply and Verify isolation

The scheduler SHALL execute two authorized project Runs concurrently through
the existing durable dispatcher and native Apply/Verify runner. Each Run SHALL
retain its own executor identity, worktree, candidate, and stage evidence.

#### Scenario: B completes before A is released

- **GIVEN** two authorized private projects with valid proposals and separate
  managed worktree roots
- **WHEN** the real scheduler dispatches Apply for both projects and A's
  external Apply remains blocked
- **THEN** B completes Apply and Verify with its own identity, worktree,
  candidate, and evidence before A is released, and A remains in Apply

### Requirement: A failed B Run cannot mutate A

The scheduler SHALL contain a failure in B's native Verify Run without changing
A's Run state, candidate, worktree, executor identity, or evidence.

#### Scenario: B Verify fails while A is blocked

- **GIVEN** A is blocked in external Apply and B has its own candidate
- **WHEN** B's external Verify returns a controlled failure
- **THEN** B is failed or paused with its own evidence, A remains unchanged,
  and A can subsequently complete when released
