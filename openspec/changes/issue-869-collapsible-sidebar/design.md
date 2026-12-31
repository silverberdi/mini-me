# Design

## Context

The authenticated Angular shell already uses one `globalNavigation` template in its desktop sidebar and mobile drawer. The desktop width is fixed at 256 px; the mobile drawer is hidden at 640 px and above. The shared links are canonical; no new navigation model is necessary.

## Goals / Non-Goals

- Keep one navigation template, and pass presentation context explicitly so the mobile labels remain visible even if desktop is collapsed.
- Keep the desktop rail compact but usable, with existing SVG icons, native focus, accessible link names and tooltips.
- No change to router targets, application data, provider settings, scheduler, backend, auth, or refresh lifecycle.

## Decisions

1. Use a single local desktop preference (expanded by default) in the shell. Persist only the Boolean presentation preference through guarded localStorage; no API or operational data storage. This avoids global service changes.
2. Use explicit fixed expanded/compact width and non-shrinking aside, with existing flexible main area. Leave main's existing readable maximum width rather than stretching indefinitely. The shared template receives compact mode only for the desktop outlet; mobile remains expanded. Compact labels are exposed through accessible link names, with hover/focus labels; existing version footer may hide in compact mode so only icon navigation and toggle remain. Existing SVG icons retain size.
3. Add a real button with Spanish accessible name, aria-controls and aria-expanded. Preserve active-route style and existing click handling. No new dependencies or duplicate links.

## Risks / Trade-offs

- A hidden desktop preference could accidentally hide mobile labels → test resize from compact desktop to mobile and existing drawer regression.
- Narrow widths or overflow could clip icon tooltips → verify tablet/desktop and mobile using bounding rectangles and viewport overflow checks.
- Browser storage can be denied → catch access failures; in-session toggle remains usable.
- No DB migration, deploy or configuration change; reverting the shell code restores the prior layout, leaving an inert local preference.
