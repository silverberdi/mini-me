## Why

The authenticated application shell hides its only global sidebar below the `sm` breakpoint, leaving mobile operators without a consistent way to reach the existing application sections. A mobile drawer exposes those same destinations while preserving their current routes and navigation authority.

## What Changes

- Add a mobile menu control and responsive navigation drawer for the existing sidebar destinations.
- Close the drawer after navigation, an outside click, or Escape, and expose its state through accessible control attributes.
- Keep the desktop sidebar and the existing route definitions and primary destination model intact.
- Add focused real-browser coverage for mobile opening, navigation, dismissal, and responsive layout.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `pwa-responsive-and-offline-pwa`: Define access to the existing global navigation from mobile viewports through an accessible drawer without changing route or primary-destination semantics.

## Impact

- `frontend/src/app/app.component.ts`: authenticated application shell and existing sidebar links.
- `frontend/src/app/app.routes.ts`: consulted to confirm all drawer destinations already exist; no route changes are planned.
- `frontend/e2e/`: add a focused Playwright spec for the mobile navigation interaction.
- No API, database, migration, external dependency, or deployment changes.
