## 1. Shared Responsive Navigation

- [x] 1.1 Refactor the existing eight sidebar links into one reusable navigation template, preserving labels, route targets, active-route styling, and the Dashboard/Proyectos primary-destination model.
- [x] 1.2 Add the authenticated mobile menu control and drawer below 640px; synchronize its accessible label and `aria-expanded` state, and close it on route selection, backdrop activation, and Escape while retaining the desktop sidebar at 640px and above.

## 2. Browser Verification

- [x] 2.1 Add `frontend/e2e/mobile-navigation-drawer.spec.ts` using the configured served application and isolated E2E environment; verify all eight destinations, mobile open/close behavior, route selection, Escape, backdrop dismissal, desktop visibility, and no horizontal overflow at 360px and 390px.
- [x] 2.2 Run the focused real-browser scenario: `npm --prefix frontend run test:e2e -- e2e/mobile-navigation-drawer.spec.ts`.

## 3. Change Validation

- [x] 3.1 Run strict OpenSpec validation for `issue-634-mobile-navigation-drawer` and confirm the delta covers the Issue's observable navigation and accessibility requirements.
