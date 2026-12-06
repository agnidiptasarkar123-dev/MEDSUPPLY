# MedSupply Design System Specification — Dawn & Dusk

## 1. Visual Architecture
Dawn & Dusk enforces strict separation between **theme variables** (`themes.css`), **base design constants** (`tokens.css`), **type scale** (`typography.css`), **two-level glass surfaces** (`glass.css`), **motion transitions** (`motion.css`), and **layout utilities** (`global.css`). Page components must reference CSS custom properties exclusively (`var(--...)`); raw hex literals and emoji characters are blocked by `frontend/scripts/check-tokens.mjs`.

## 2. Complete Token Matrix

### Spacing (`4px` base)
`--space-1: 4px`, `--space-2: 8px`, `--space-3: 12px`, `--space-4: 16px`, `--space-6: 24px`, `--space-8: 32px`, `--space-12: 48px`, `--space-16: 64px`

### Shape & Radii
- `--radius-page: 28px` (cards, panels)
- `--radius-inner: 18px` (nested sub-surfaces, charts, tables)
- `--radius-pill: 999px` (buttons, chips, status badges, floating navigation rail)
- `--radius-hero: 36px 36px 36px 10px` (asymmetric command-center focal card with `corner-shape: squircle` progressive enhancement)

### Typography
- `--font-display: "Fraunces", Georgia, serif` (Latin `400`, `600`, self-hosted WOFF2)
- `--font-sans: "Instrument Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` (Latin `400`, `500`, `600`, `700`, self-hosted WOFF2)
- `--font-mono: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace`
- Scale: `12px`, `14px`, `16px` (base body), `20px`, `28px`, `44px`, `64px`
- Tabular numeric alignment (`font-variant-numeric: tabular-nums`) on all inventory counts, days-of-cover, percentages, and table metrics.

### Semantic Status Pairing (Text + Icon/Shape + Border)
Every status token defines `--status-<name>-bg`, `--status-<name>-fg`, and `--status-<name>-border`:
- `critical` (octagon/alert icon), `high` (triangle warning), `medium` (clock/circle-dot), `low` / `healthy` (check-circle), `unknown` / `insufficient` (help-circle), `proposed` (arrow-right), `approved` / `completed` (shield-check / check-circle-2), `rejected` (x-circle), `in-transit` (truck/send), `hypothetical` (flask-conical + dashed border).
