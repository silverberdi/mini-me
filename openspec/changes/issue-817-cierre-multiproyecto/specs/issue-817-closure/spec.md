# Issue 817 closure isolation

## ADDED Requirements

### Requirement: Project closure remains isolated

Each completed run MUST retain its own PR1, documentation PR, issue closure, worktree, and durable evidence without changing another project's active run.

#### Scenario: Two projects close independently

- **WHEN** the scheduler completes closure for two authorized projects
- **THEN** each project has its own terminal closure evidence and neither project waits on the other
