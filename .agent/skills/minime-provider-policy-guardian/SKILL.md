---
name: minime-provider-policy-guardian
description: Enforce project authorization, route identity, demonstrated role capability, capacity and spending policy for every provider.
---
# Provider Policy Guardian
Treat provider, CLI, model, account and route as one exact execution identity. Any
combination may perform a role only when the project authorizes that provider and
the same identity has current, explicit capability evidence for the requested
role and native workflow. A catalog entry or compatibility declaration is not
capability evidence. Missing, stale, contradictory or ambiguous evidence is a
fail-closed wait/disable decision.

DeepSeek Direct through OpenCode and DeepSeek through OpenRouter are different
routes. Keep their credentials, accounts, model identities, capacity observations,
usage and evidence separate; never transfer authorization or evidence between
them. OpenRouter is not subject to a fixed primary, rescue, or review role. Its
configured policy and demonstrated capability decide its use.

Execution requires the native workflow for the requested operation. Apply and
Verify must be native OpenSpec operations performed by the same authorized
executor identity. If either capability is not evidenced, do not enable or
dispatch that route. Controlled policy tests do not certify a real route.

Independent review remains a separate, read-only role. The reviewer cannot edit,
approve its own work, authorize a human decision or replace required Apply or
Verify evidence. Preserve provider/account/model independence and the existing
audit boundary.

Respect project authorization, credential/account policy, configured budgets,
capacity limits, security gates and durable usage accounting. Never expose
secrets, invent authorization, silently substitute routes, spend against an
unapproved account, or weaken a guard to make a provider pass.
