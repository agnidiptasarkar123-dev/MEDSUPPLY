# MedSupply Frontend Architecture (Dawn & Dusk)

## Technology Stack
- **Framework**: React 19 + TypeScript (`strict: true`, `noImplicitAny: true`, `noUncheckedIndexedAccess: true`)
- **Design System**: Dawn (Alabaster Stone Light) & Dusk (Mulberry & Raised Plum Dark) with glassmorphism navigation overlays and opaque content panels
- **Typography**: Self-hosted `Fraunces` (400, 600) and `Instrument Sans` (400, 500, 600, 700) subsetted Latin `.woff2` packages in `frontend/src/assets/fonts/` (zero external CDN requests)
- **Build Tool**: Vite 6 with route-based `React.lazy` code splitting
- **Routing**: `react-router-dom` v7 across 12 authenticated operational views plus `NotFoundPage`
- **Icons**: `lucide-react` 1.75px vector icons paired with explicit text labels (zero emoji)
- **Testing**: Vitest + React Testing Library (`frontend/src/test/`) and Playwright + `@axe-core/playwright` (`frontend/e2e/`)

## Project Structure (`frontend/src/`)
- `styles/`: Modular CSS tokens (`tokens.css`, `themes.css`, `typography.css`, `glass.css`, `motion.css`, `global.css`). Verified via `scripts/check-tokens.mjs` to prohibit un-tokenized hex drift.
- `accessibility/palette.ts`: Programmatic sRGB relative luminance & alpha-compositing WCAG 2.2 AA verification across opaque, glass, and worst-case mesh overlays in both Dawn and Dusk.
- `api/client.ts` & `api/endpoints.ts`: Cookie-authenticated `fetch` wrapper (`credentials: "include"`), double-submit `X-CSRF-Token`, `Idempotency-Key`, `AbortController` cancellation, bounded GET cache + mutation invalidation, and typed endpoint wrappers. Zero JWTs in web storage.
- `context/AuthContext.tsx` & `context/ThemeContext.tsx`: Server-verified session hydration (`GET /api/v1/auth/me`) and persistent `data-theme="light" | "dark"` switching.
- `components/AppShell.tsx` & `components/AmbientMesh.tsx`: Detached floating pill-shaped glass navigation rail (collapsing to a mobile floating bottom capsule + full menu drawer at <= 900px), keyboard shortcuts dialog (`?`), online/offline detector banner, and subtle fixed color mesh layer.
- `components/primitives/`: `Surface`, `GlassSurface`, `PageContainer`, `Button`, `IconButton`, `Chip`, `StatusBadge`, `Input`, `SearchField`, `Select`, `Textarea`, `Checkbox`, `Dialog`, `Tabs`, `Tooltip`, `Table`, `SortableHeader`, `TablePagination`, `Skeleton`, `EmptyState`, `ErrorState`, `DataQualityNotice`, `SectionHeader`, `MetricDisplay`, `EvidencePanel`, and `ToastProvider`.
- `components/Charts.tsx`: Dual-series SVG `TimeSeriesSupplyChart` (observed vs dashed forecast demand + 95% prediction bounds + stock trajectory + `SIMULATED LIVE` indicator + accessible `View Data Table`) and `ForecastBandChart`, plus directional-normal `NetworkTopologySvg` with separated bidirectional curves, corridor disruption pills, and keyboard-focusable node controls.
- `utils/datetime.ts`: Explicit UTC-to-`Asia/Kolkata` conversion helpers (`formatDisplayDateTime`, `formatDisplayDate`, `formatRelativeAge`, `formatRemainingMinutes`) preventing local browser date-shift on pure ISO dates.
- `components/brand/MedSupplyBrand.tsx` & `public/assets/brand/`: Original SVG geometric vector mark, light/dark/monochrome lockups, favicon, app icon, and geometric construction sheet (`docs/brand/medsupply-logo-construction.svg`).
- `components/DecisionReasoningContent.tsx` & `components/ExplanationDrawer.tsx`: Unified 11-section Module 05 traceability panel shared across the modal drawer and standalone `/reasoning` route.
- `pages/`: 12 lazy-loaded routes (`DashboardPage`, `InventoryPage`, `PredictionsPage`, `ExpiryPage`, `RedistributionPage`, `ProcurementPage`, `DecisionReasoningPage`, `SimulationLabPage`, `NetworkPage`, `ReportsPage`, `ApprovalsAuditPage`, `SettingsPage`) plus `LoginPage` and `NotFoundPage`.
