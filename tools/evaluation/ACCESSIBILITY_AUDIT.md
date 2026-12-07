# Accessibility & Inclusive Design Audit (Judge E)

- **Automated WCAG 2.2 AA Scanning**: `@axe-core/playwright` (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`) across LoginPage, Demo Admin Approvals Queue, and all 12 authenticated routes plus 404 fallback in `frontend/e2e/platform.spec.ts`.
- **Contrast Verification**: 57 Dawn/Dusk/Login glass contrast assertions evaluated via sRGB relative luminance + alpha compositing in `frontend/src/accessibility/palette.ts` (`contrast.test.ts`).
- **Keyboard-Only Operation**: Verified Tab/Shift+Tab/Enter/Arrow navigation across Login form, range Tabs (`1M` -> `6M`), dialog Focus-trap + Escape dismissal, and Facility node selection buttons.
- **Viewports & Motion**: E2E overflow assertions at `1440x900`, `768px`, `390x844`, and `320x720`; `prefers-reduced-motion`, `prefers-reduced-transparency`, and `forced-colors` rules verified in CSS.
- **Accessible Charts**: Dual-series `TimeSeriesSupplyChart` and `ForecastBandChart` supply SVG `<title>`, `aria-label`, non-color-only dashed/solid legends, and one-click `View Data Table` alternatives.
