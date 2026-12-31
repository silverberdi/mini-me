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
3. Keep the desktop sidebar independently sized and sticky beneath the 4-rem top header (viewport-height budget, with dynamic viewport units and fallback), aligned to the start of the flex row instead of stretching with main. Only the links region scrolls internally if viewport height is insufficient; the toggle and expanded version footer remain anchored and accessible. The main document scroll stays unchanged. Keep flyout labels visible outside the compact rail using viewport-aware placement or an accessible tooltip that is not clipped by the scroll region. Preserve accessibility at short heights and zoom; the mobile drawer is unaffected.
4. Add a real button with Spanish accessible name, aria-controls and aria-expanded. Preserve active-route style and existing click handling. No new dependencies or duplicate links.

## Risks / Trade-offs

- A hidden desktop preference could accidentally hide mobile labels → test resize from compact desktop to mobile and existing drawer regression.
- Narrow widths or overflow could clip icon tooltips → verify tablet/desktop and mobile using bounding rectangles and viewport overflow checks.
- Long page content can stretch the flex row or hide the version → use an independently bounded, sticky aside; test scrolling main content plus a short viewport with internal navigation scrolling.
- Browser storage can be denied → catch access failures; in-session toggle remains usable.
- No DB migration, deploy or configuration change; reverting the shell code restores the prior layout, leaving an inert local preference.
