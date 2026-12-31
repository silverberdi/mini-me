# Tasks

- [x] 1.1 Update Create and Edit modals in `frontend/src/app/features/proyectos/proyectos.component.ts` to use a wide viewport-bounded desktop layout without unnecessary vertical scroll and responsive narrow-screen stacking without horizontal overflow.
- [x] 1.2 Update `frontend/src/app/shared/model-combobox.component.ts` so the dropdown popup positions relative to the viewport (`position: fixed`, auto-flip above/below, clamped width and height, internal list scroll) without clipping by modal overflow or footer.
- [x] 1.3 Verify in Playwright headless Chromium across desktop (`1280x800` / `1440x900`) and narrow (`390x844`) viewports: open all 4 role dropdowns (especially `Fallback` / `Review`), search/select without clipping, verify save & modal close, and capture before/after screenshots; run focused unit tests (`node --test frontend/tests/unified-searchable-model-catalog.test.mjs`) and `npm --prefix frontend run build`.
