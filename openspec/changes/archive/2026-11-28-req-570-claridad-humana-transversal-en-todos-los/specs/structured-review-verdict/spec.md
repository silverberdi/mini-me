# Spec Delta

## ADDED Requirements

### Requirement: Review findings are actionable and understandable to the operator
Any review verdict or finding that feeds a human gate SHALL use clear Spanish and explain the functional location, violated requirement, observed evidence, expected correction and consequence of each available decision. A finding SHALL identify the relevant file, task, spec or review evidence with a navigable reference or extract; a severity, verdict, line number, SHA or other internal identifier SHALL not be presented alone. Options SHALL state what correction or rejection will be applied, what candidate evidence remains valid or is discarded, and what durable state the Run and candidate will retain, while preserving the structured verdict and independent-review authority.

#### Scenario: Review finding explains a substantive defect
- **WHEN** an independent reviewer reports a blocker or major finding that pauses the Run
- **THEN** the human gate explains in Spanish what is wrong, where it is, which requirement is affected, what evidence proves it, and the correction expected
- **AND** the location and candidate identity are accompanied by readable context rather than raw identifiers alone.

#### Scenario: Review decision states candidate consequence
- **WHEN** the operator receives options to request changes, accept a review outcome or inspect evidence
- **THEN** each option describes what will happen to the candidate, which findings or evidence remain, and whether the Run can advance or stays stopped
- **AND** the machine-readable verdict and authorized response value are preserved unchanged.

#### Scenario: Ambiguous review output is surfaced safely
- **WHEN** a verdict or finding cannot be parsed or lacks enough context to explain its location or consequence
- **THEN** the system presents the missing context plainly, records the diagnostic evidence, and keeps the Run stopped
- **AND** it does not convert an ambiguous result into approval or an unexplained generic rejection.
