## MODIFIED Requirements

### Requirement: Provider failure is fail-closed

OpenCode adapter failures, including quota exhaustion, timeout, authentication failure, unavailable host CLI, malformed output, or OpenRouter/API errors, MUST terminate the current invocation safely and delegate recovery or fallback to the existing provider policy. Failure classification MUST distinguish provider quota or authentication failures from permission and tool denials using evidence tied to the failure cause; incidental status codes or provider terms elsewhere in stderr MUST NOT override a more specific denial classification.

#### Scenario: OpenRouter quota or timeout
- **WHEN** an OpenRouter-backed OpenCode call exhausts quota or times out
- **THEN** mini me MUST preserve the failure evidence, MUST avoid an unapproved retry or fallback spend, and MUST fail closed under the existing provider policy

#### Scenario: Partial tool failure
- **WHEN** a tool command fails or OpenCode exits with an incomplete or ambiguous result
- **THEN** the result MUST be non-authoritative until verified by the applicable official workflow and MUST NOT advance, merge, close, or deploy the candidate

#### Scenario: Permission denial contains incidental provider markers
- **GIVEN** OpenCode reports a permission or tool denial and its diagnostic output also contains an incidental `429`, `402`, `rate limit`, or `quota` string
- **WHEN** mini me classifies the failed invocation
- **THEN** it MUST preserve the permission or tool denial as the cause and MUST NOT classify the failure as provider quota or rate limit unless the failure evidence explicitly identifies that as its cause

#### Scenario: Strong quota and denial diagnostics conflict
- **GIVEN** a failed invocation contains a permission or tool denial and a separate diagnostic explicitly reports quota exhaustion or rate limiting
- **WHEN** mini me cannot determine which diagnostic caused the process failure
- **THEN** it MUST preserve the diagnostics and classify the result as a generic process failure rather than guessing quota or denial precedence
