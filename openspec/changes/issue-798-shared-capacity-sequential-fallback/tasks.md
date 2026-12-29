# Tasks

## 1. Durable policy and admission authority

- [x] 1.1 Add validated shared-resource and sequential-fallback fields to the existing project execution policy, defaulting to unconfigured/normal mode; verify legacy policy JSON still loads and missing configuration does not block admission.
- [x] 1.2 Extend the existing durable dispatcher to enforce configured shared-resource capacity and emit a durable wait reason while preserving the existing project claim, release, fencing, and recovery paths; verify with a focused PostgreSQL dispatcher test.
- [x] 1.3 Enforce the explicit sequential fallback at scheduler admission and dispatcher claim boundaries, preserving active Runs and project pauses; verify enable, drain, one-dispatch, and disable transitions with focused tests.
- [x] 1.4 Validate the single explicit capacity at the authoritative project-policy write boundary, serialize concurrent writes per resource, reject conflicting saves before mutation, and verify both write orders plus a concurrent PostgreSQL save while preserving unrelated/unconfigured projects.

## 2. Remove legacy rotation decision path

- [x] 2.1 Replace scheduler and project-service Round Robin selection with deterministic parallel authorized-project selection and make legacy `rotation_enabled` inert; verify A/B/C normal-mode admission is independent and FIFO per project.
- [x] 2.2 Remove the legacy rotation API and Proyectos control without adding a replacement UI; verify the focused frontend source test and API route inventory no longer expose the old control.

## 3. Private integration evidence

- [x] 3.1 Add a controlled scheduler test that uses isolated PostgreSQL, two projects sharing capacity one, a third project with another resource, and controlled executors; verify shared wait, C progress, release, FIFO, no duplicate claims, and unchanged permissions/pauses.
- [ ] 3.2 Add a controlled fallback test through the real scheduler entry point; verify active Runs drain without cancellation, no new Run is admitted while draining, one effective dispatch after drain, normal parallel admission after disable, and no model/provider invocation.
- [x] 3.3 Run only the focused tests for this Change, strict-validate OpenSpec, record the candidate SHA and CI command, and prepare the draft PR plus the single GitHub closure comment without merge or deployment.
