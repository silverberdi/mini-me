# Shared external intervention guidance

Codex, Antigravity, and any other configured assistant use this same guidance
when an authorized operator asks them to record an out-of-band intervention.

1. Locate and validate the project, Run, stage, and optional attempt through the
   existing authenticated API contract:
   `POST /api/v1/projects/{project_id}/runs/{run_id}/external-interventions`.
2. Register one append-only audit fact through that contract with the
   idempotency ID, reason, action, actor, and sanitized evidence reference.
3. Reuse the idempotency ID only for the same project, Run, and stage. A
   conflicting identity is rejected; do not retry it through another route.
4. This registration records evidence only. It does not dispatch an agent,
   invoke Watchdog, alter claims, transition a Run, or answer a governance gate.
5. Reading logs, making a recommendation, approving governance, an unsuccessful
   action, or an action performed under Watchdog authority is not an external
   rescue. Watchdog outcomes remain classified as `watchdog_recovery`.

There is one authorized registration path and one durable ledger. Do not add a
provider-specific command parser, alias, or rescue endpoint.
