# Accessibility Statement (WCAG 2.2 Level AA)

MedSupply is engineered to conform with Web Content Accessibility Guidelines (WCAG) 2.2 Level AA across all 12 authenticated operational routes, the sign-in flow, the fallback not-found route, and both Dawn (Light) and Dusk (Dark) themes.

## Implemented Measures
- **Keyboard & Focus Management**: Complete keyboard operability across navigation rail links, bottom mobile capsule, modals/drawers (`role="dialog"`, `aria-modal="true"`, Tab/Shift+Tab trapping, Escape dismissal, focus restoration), interactive facility filters, and shortcuts modal (`?`, `Alt+D`, `Alt+G`).
- **Skip Navigation & Landmarks**: Global `Skip to main content` link targeting `<main id="main-content">`, distinct `<aside>`, `<header>`, `<nav>`, and `<main>` landmarks, and scrollable tables marked `role="region" aria-label="..." tabIndex={0}`.
- **Contrast-Verified Glass & Surfaces**: Programmatically verified via `frontend/src/accessibility/palette.ts` and `contrast.test.ts` (57/57 checks passing >= 4.5:1 text contrast and >= 3:1 control borders across Dawn/Dusk opaque cards, split dark-aubergine login glass panels, and worst-case ambient mesh composites).
- **No Color-Only Signifiers**: Semantic status indicators pair contrast-checked backgrounds/foregrounds with crisp Lucide vector icons, readable text badges, dashed borders on hypothetical simulation tags, and dashed stroke geometry on vulnerable transit links.
- **Accessible Charts & Evidence Tables**: All forecast charts and topology schematics expose semantic `aria-label` + `<title>` metadata and one-click `View Data Table` tabular alternatives with `<th scope="col">`.
- **User Preference Support**: Respects `prefers-reduced-motion: reduce`, `prefers-reduced-transparency: reduce` (converting frosted glass to opaque readable stone/plum panels), and `forced-colors: active`.
- **Automated Verification**: Enforced continuously via `eslint-plugin-jsx-a11y`, Vitest contrast/component tests, and `@axe-core/playwright` scanning every route and viewport (`1440px`, `768px`, `320px`) against `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, and `wcag22aa`.
