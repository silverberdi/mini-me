# Tasks

## 1. Durable policy and admission authority

- [x] 1.1 Add validated shared-resource fields to the existing project execution policy, defaulting to unconfigured mode; verify legacy policy JSON still loads and missing configuration does not block admission.
- [x] 1.2 Extend the existing durable dispatcher to enforce configured shared-resource capacity and emit a durable wait reason while preserving the existing project claim, release, fencing, and recovery paths; verify with a focused PostgreSQL dispatcher test.
- [x] 1.4 Validate the single explicit capacity at the authoritative project-policy write boundary, serialize concurrent writes per resource, reject conflicting saves before mutation, and verify both write orders plus a concurrent PostgreSQL save while preserving unrelated/unconfigured projects.

## 2. Private integration evidence

- [x] 2.1 Add a controlled scheduler test that uses isolated PostgreSQL, two projects sharing capacity one, a third project with another resource, and controlled executors; verify shared wait, C progress, release, FIFO, no duplicate claims, and unchanged permissions/pauses.
- [x] 2.2 Run only the focused tests for this Change, strict-validate OpenSpec, record the candidate SHA and CI command, and prepare the draft PR plus the single GitHub closure comment without merge or deployment.

## Discarded scope

- The former global sequential-fallback configuration, API, dispatcher limit, and task 3.2 are discarded by the operator decision recorded in PR comment 8200234082. They must not be reintroduced or marked as completed.
