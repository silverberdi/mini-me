---
name: minime-openspec-change-author
description: Author the next mini me OpenSpec change from the canonical roadmap without scope creep.
---
# OpenSpec Change Author
Only create the next roadmap stage after the previous stage is fully closed/archived and the human explicitly advances. Use OpenSpec-native workflows. Proposal states value/non-goals; specs are observable with failure/denial scenarios; design resolves implementation-shaping choices; tasks are small/testable. Never pre-create future active changes.

## `tasks.md` Verifiability Rule
- Every task in `tasks.md` MUST be executable and verifiable locally inside the candidate worktree during `apply`/`verify` before any PR is opened.
- NEVER add tasks to `tasks.md` that require executing remote GitHub Actions/CI workflows, publishing remote CI artifacts, merging PRs, or deploying/migrating production. For CI requirements, scope the task to authoring/validating the workflow definition and running equivalent checks locally.
