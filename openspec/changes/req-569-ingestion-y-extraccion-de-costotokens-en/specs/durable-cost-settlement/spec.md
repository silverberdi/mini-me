# Durable Cost Settlement Specification

## MODIFIED Requirements

### Requirement: Verified invocation cost settlement

The system SHALL settle every completed provider invocation or execution stage for which authoritative usage and monetary cost are available, associating the entry with the project, provider, model when supplied, amount, source usage identity, and observation timestamp.

#### Scenario: Completed DeepSeek invocation is settled

- **WHEN** a DeepSeek Direct invocation completes with provider-verified usage and a verifiable monetary amount
- **THEN** the system records one liquidated `budget_ledger` entry for the project with DeepSeek Direct identity, model, amount, usage identity, and observed timestamp

#### Scenario: Completed Codex invocation is settled

- **WHEN** a Codex invocation completes and its execution contract exposes authoritative usage and cost
- **THEN** the system records the observed amount in `budget_ledger` with the project, Codex provider identity, model when available, and timestamp

#### Scenario: Completed OpenCode invocation with extracted tokens and cost is settled

- **WHEN** an OpenCode invocation completes under confinement and its session or response metadata contains input/output tokens and observed provider cost
- **THEN** the system records a liquidated `budget_ledger` entry with the verified provider identity, model, amount, usage identity, and observed timestamp
