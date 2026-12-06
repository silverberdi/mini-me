## Context

See `proposal.md` for the user problem and scope. `AppComponent` owns the authenticated application shell. Its desktop sidebar currently contains eight inline Angular route links and is hidden below Tailwind's `sm` breakpoint (640px). `app.routes.ts` already defines every route requested by Issue #634. The shell contract keeps Dashboard and Proyectos as the primary destinations.

## Goals / Non-Goals

**Goals:**

- Make the existing global destinations reachable from a phone-sized viewport.
- Keep one source of navigation markup and preserve existing labels, route targets, and primary-destination status.
- Keep the desktop sidebar behavior and support dismissal through route selection, outside activation, and Escape.

**Non-Goals:**

- Add or rename routes, change route authorization, or change which destinations are primary.
- Add a navigation service, package, API, persisted state, or backend behavior.
- Redesign unrelated header controls or page content.

## Decisions

1. **Reuse one navigation template in the existing shell.** Extract the current link markup into a reusable Angular template rendered by the desktop sidebar and mobile drawer. This preserves the exact route and label set without maintaining a second hand-copied menu. A separate mobile link list was rejected because future desktop updates could leave mobile navigation out of sync.
2. **Use local shell state for the drawer.** A small `AppComponent` state value controls the trigger's `aria-expanded`, drawer visibility, and backdrop. Route selection, backdrop activation, and Escape close it. A new service or router-level state was rejected because the state is transient and local to one shell component.
3. **Keep responsive behavior at the existing breakpoint.** Show the mobile trigger and drawer below 640px and keep the existing sidebar at 640px and above. No route or primary-destination semantics change.
4. **Verify the interaction in the real browser.** Add one focused Playwright spec for open state, all eight destinations, route selection and automatic close, Escape, backdrop dismissal, desktop visibility, and horizontal overflow at narrow mobile widths. Use the repository's configured isolated E2E environment; no mocked assertion is presented as browser E2E evidence.

## Removal Ledger

| Item | Current owner / consumers | Action in this Change |
| --- | --- | --- |
| Mobile-unavailable global navigation | The authenticated shell's `<aside>` is hidden below `sm`; mobile has no equivalent global menu | **REPLACE** the single-use sidebar markup with one reusable navigation template and render it in the mobile drawer below 640px |
| Existing eight route links and active-route styling | `AppComponent` links consumed by Angular Router; destinations are defined in `app.routes.ts` | **RETAIN** labels, `routerLink` targets, and active-route behavior; do not add a route table or duplicate nav data |
| Route definitions and authorization | `app.routes.ts` and existing route components | **RETAIN** unchanged; the drawer only navigates to routes already present |
| Database state, migrations, API writers, and external integrations | Not used by shell navigation | **NONE**; this Change adds no durable state or external side effect |
| Regression coverage for the new responsive contract | Focused Playwright spec introduced by this Change against the existing served application | **ADD** real-browser coverage; retain and adjust only assertions that need to recognize the reusable markup |

## Risks / Trade-offs

- **[Risk]** Two rendered instances of a shared template could expose duplicate focusable links if responsive visibility is incorrect → **Mitigation:** keep the inactive responsive region `display: none`, and assert the visible navigation and mobile control at both sides of the 640px breakpoint.
- **[Risk]** A narrow screen could clip long labels or leave the page horizontally scrollable → **Mitigation:** constrain drawer width to the viewport and verify 360px and 390px browser layouts with no horizontal overflow.
- **[Risk]** A dismissed drawer could leave `aria-expanded` stale → **Mitigation:** drive all close paths through the same local state and assert the attribute after each interaction in Playwright.

## Migration Plan

No data migration is needed. Rollback consists of reverting the shell template and drawer changes; existing routes and persisted state are unaffected.
