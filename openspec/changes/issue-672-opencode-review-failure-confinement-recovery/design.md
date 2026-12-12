## Context

See `proposal.md` for the problem statement. The adapter currently classifies provider failures by scanning stderr for markers; this can let incidental text outrank the actual tool failure. Review execution sets `read_only_worktree`, and the process sandbox mounts the candidate read-only, but OpenCode can still attempt its own external-directory capability. CODE_REVIEW already stores attempt details and has a run-bound recovery authorization/API/UI path; the coordinator currently returns a generic paused outcome for provider errors.

## Goals / Non-Goals

**Goals:** Make failure cause classification specific; enforce the reviewer’s candidate-only access policy at both OpenCode and process boundaries; connect CODE_REVIEW provider failure to the existing bounded, operator-authorized recovery flow.

**Non-Goals:** Add a retry engine, new persistent state, automatic fallback provider spending, change review approval rules, or alter deployment behavior.

## Decisions

1. **Give specific permission/tool denial evidence precedence over incidental provider markers.** Parse structured OpenCode failure events or the narrowest available diagnostic associated with the failed operation. Keep existing timeout/auth/quota/process categories when evidence supports them. If evidence conflicts or is insufficient, classify conservatively as a non-provider process/tool failure rather than infer quota from a token appearing anywhere in stderr. This preserves the adapter’s existing role as classifier; retry and fallback remain policy-owned. A global string scan is rejected because unrelated output is not causal evidence.

2. **Enforce read-only review at both provider and OS boundaries.** Configure OpenCode’s native permission policy with deny-by-default access; allow only `read`, `list`, `glob`, and `grep` for the active worktree, and deny `external_directory` without an interactive approval prompt. This prevents shell, edit, subagent, and unneeded tool paths from bypassing the external-directory rule. Keep the candidate mount read-only in process confinement on every supported host, including macOS. Support only a CLI permission schema verified by the real installed CLI; fail closed on unknown majors until their schema and denial behavior are verified. Run both permission-schema discovery and CLI availability preflight through that same read-only process confinement, so no OpenCode version probe executes outside the candidate boundary. The policy must not hide the runner’s process-private HOME/XDG config, state, cache, temp, or runtime directories from OpenCode startup. Preserve the existing `/run/minime-agent` private runtime bind and verify startup, tool denial, and prompt-attachment access under the effective policy. Keep review prompt transport within the managed worktree. If the installed OpenCode capability or process sandbox cannot enforce the policy while keeping its managed runtime available, refuse to run that review. A prompt-only instruction is rejected because it does not enforce filesystem access; relying only on the provider permission dialog is also insufficient.

3. **Reuse run-bound recovery instead of adding a retry state machine.** Persist a clear provider failure and attempt identity in the CODE_REVIEW result, then expose the existing explicit recovery authorization action. Each retry requires a new single-use authorization bound to the Run and prior attempt; a failed retry pauses again and cannot auto-dispatch. This keeps control with the operator and avoids repeated scheduler calls or unapproved spend without adding retry counters or state.

## Risks / Trade-offs

- [OpenCode permission behavior varies by installed version] → Use the verified V1 schema only, verify the effective invocation configuration and a real external-path denial, and fail closed for unknown majors.
- [Provider stderr may not identify a causal event clearly] → Preserve raw redacted evidence and use a conservative process/tool classification when causal attribution is ambiguous. A bare HTTP status or incidental provider marker on a separate line is not strong quota evidence and does not override an explicit denial; if both a strong quota diagnostic and a denial are present on separate diagnostics, classify as generic process failure.
- [Recovery UI eligibility may not include all coordinator failure shapes] → Align persisted status and attempt fields with the existing recovery API/UI contract and cover the complete CODE_REVIEW path in focused tests.

## Migration Plan

No database migration is expected. Existing runs retain their stored review outcomes; new attempts use the clarified classifications and recovery presentation. Rollback is the normal code rollback; no data conversion is required. Production deployment remains the project’s CI/CD responsibility.
