# MedSupply — Dawn & Dusk Design Decisions (`Phase 0`)

**Design System**: Dawn & Dusk  
**Design Philosophy**: Calm Clinical Instrument  
**Accessibility Standard**: WCAG 2.2 Level AA  

---

## A. Design Personality

Three governing traits shape every token, layout proportion, and micro-interaction:

1. **Calm**
   - **Colour & Canvas**: Warm oat canvas (`#F6EFE9`) in Dawn and deep mulberry (`#21122B`) in Dusk avoid stark clinical `#FFFFFF` glare and cold blue-black monitor aesthetics. Background organic colour blobs remain deeply blurred (`96px`) behind translucent surfaces with zero distracting pulses or bouncing alerts.
   - **Layout**: Generous internal card padding (`24px`–`32px`), bounded prose line width (`~70ch`), and deliberate breathing space let coordinators read forecasts and uncertainty notes without spreadsheet fatigue.
2. **Precise**
   - **Typography & Numerals**: Self-hosted `Instrument Sans` handles UI labels, tables, and numerical columns with `font-variant-numeric: tabular-nums` so stock counts, days-of-cover, and order multiples align vertically down to the unit.
   - **Evidence Separation**: Advisory suggestions, baseline metrics, committed transfers, conditional procurement, and counterfactual Digital Twin results remain visually distinguished by explicit shape+icon badges and bounded cards — never blended into one ambiguous number.
3. **Warm**
   - **Display Voice & Geometry**: Soft editorial display headings in self-hosted `Fraunces` paired with organic corner geometry (`28px` cards, `999px` pill buttons/chips, `36px 36px 36px 10px` signature hero card) give critical last-mile logistics tools human clarity without sacrificing authority.

---

## B. Real Product Design References

1. **Oura (`https://ouraring.com`)**
   - *Borrowed Principle*: Editorial calm around biometric/operational health metrics; using warm sandstone/oat paper tones (`#F6EFE9` lineage) and outcome-first framing rather than neon fitness/monitoring alarms.
   - *Useful UI Pattern*: Pairing restrained serif display headings with crisp tabular numerical callouts anchored in personal/facility baselines.
   - *Avoid Copying*: Consumer lifestyle photography, wellness consumer framing, and hiding dense batch evidence behind overly minimal marketing cards.
   - *MedSupply Translation*: The Command Center presents regional days-of-cover and wastage alerts in plain operational copy (*"Facility A is projected to run out of Medicine X in X days"*) backed immediately by expandable numerical reasoning.
2. **Linear (`https://linear.app`)**
   - *Borrowed Principle*: Precision surface hierarchy, keyboard-first workflows, and crisp hairline dividers (`1px` subtle borders instead of heavy chrome boxes).
   - *Useful UI Pattern*: Single primary chromatic interaction accent (`#6B3FA0` orchid in Dawn, `#C9A7EB` soft orchid-violet in Dusk) reserved for active navigation states, primary CTAs, and focus indicators.
   - *Avoid Copying*: Ultra-dark monochrome `#08090A` coding-tool aesthetics or microscopic low-contrast gray helper labels.
   - *MedSupply Translation*: Fast table filtering, keyboard shortcut help dialog (`?`), accessible workflow transitions, and hairline-delimited facility/batch tables.
3. **Headspace (`https://www.headspace.com`)**
   - *Borrowed Principle*: Approachable warmth (`#FF9F6B` apricot, `#F2B84B` saffron, `#F4A6B8` rose), soft organic forms, and friendly pill-shaped controls that reduce high-stress cognitive load.
   - *Useful UI Pattern*: Soft organic SVG accents for primary KPIs and restrained palette-matched spot illustrations on empty states.
   - *Avoid Copying*: Cartoon character mascots or playful entertainment copy, which would trivialise medicine shortages.
   - *MedSupply Translation*: Restrained organic blob shapes behind high-level KPI numbers and calm palette SVG empty-state artwork — strictly zero emoji anywhere.

---

## C. Final Design Tokens (Summary Reference)

Full authoritative token definitions live in `frontend/src/styles/tokens.css` and `frontend/src/styles/themes.css`:
- **Dawn (`[data-theme="light"]`)**: Canvas `#F6EFE9`, Opaque Card `#FFFDFB`, Primary Ink `#2A1F2D` (13.84:1 on canvas), Muted Ink `#5E4F63` (6.65:1), Primary Accent `#6B3FA0` (7.38:1 on `#FFFFFF`), Accessible Critical Text `#A82D13` on `#FDF3F0` (6.31:1), Accessible Warning Text `#6F4504` on `#FCF2DC` (7.46:1), Healthy `#0E7A6B` on `#EDF9F6` (4.85:1).
- **Dusk (`[data-theme="dark"]`)**: Canvas `#21122B`, Raised Plum `#2B1838`, Primary Ink `#F5ECF2` (15.31:1 on canvas), Muted Ink `#CDB9D0` (9.65:1), Primary Accent `#C9A7EB` (8.61:1 on canvas, `#21122B` button text = 8.61:1), Critical `#FF9B82` on `#3B1B24` (7.50:1), Warning `#F6C969` on `#382917` (9.00:1), Healthy `#6BE3CE` on `#153136` (8.86:1).
- **Typography Scale (`typography.css`)**: `12 / 14 / 16 / 20 / 28 / 44 / 64` px; minimum body copy `16px`; `line-height: 1.5`; `font-display: swap`; self-hosted Latin `.woff2` (`Fraunces` + `Instrument Sans`, zero remote font CDNs).
- **Shape Tokens**: Page surfaces `28px`, inner surfaces `18px`, buttons/chips `999px`, signature hero `36px 36px 36px 10px` (`corner-shape: squircle` progressive enhancement with `border-radius` fallback).
- **Spacing Scale (`4px` base)**: `4, 8, 12, 16, 24, 32, 48, 64` px.
- **Motion (`motion.css`)**: `220ms–320ms cubic-bezier(.2,.8,.2,1)`; background mesh subtle `45s` CSS transform drift disabled automatically under `@media (prefers-reduced-motion: reduce)`.
- **Glass (`glass.css`)**: Strict 2-tier glass (`Base Glass` and `Raised Glass`) only for navigation rail, main hero/bento wrappers, and modal drawers. Opaque backing for tables/inputs/badges, plus `@supports not (backdrop-filter: blur(1px))` and `@media (prefers-reduced-transparency: reduce)` solid fallbacks.

---

## D. Primary Signature Element

**Detached Floating Glass Navigation Rail + Soft Organic Colour Mesh**:
- A pill-shaped translucent navigation rail detached from the top/left viewport edges (`margin: 16px`), floating above a quiet four-hue organic mesh (`apricot #FF9F6B`, `orchid #6B3FA0`, `rose #F4A6B8`, `pale lemon #F7E3A1` in Dawn; deep mulberry/plum/orchid tints in Dusk).
- On compact mobile viewports (`320px`), adapts into a detached floating bottom navigation capsule with a keyboard-accessible "More Routes" sheet so no horizontal rail ever crowds content.

---

## E. Three Most Important Operational Screens

1. **Dashboard (`/` — Regional Command Center)**: Asymmetric bento hierarchy putting one featured Facility Stockout Forecast hero card (`Facility A` / `Medicine X`, stockout callout, prediction band, and reasoning link) alongside a tall prioritised Recommendations Panel, four restrained organic-blob KPIs, an interactive inline SVG Facility-Link Schematic, Priority Alerts, and a Data Quality panel.
2. **Redistribution (`/redistribution`)**: Two-pane operational decision workbench showing ranked feasible transfers on the left and a complete Donor / Recipient / Transport / Feasibility Checklist / Rejection Alternatives inspector on the right, culminating in an irreversible-action confirmation dialog verifying exact source, target, batch, and quantity before Module 06 approval commits.
3. **Decision Reasoning (`/reasoning`)**: Calm, ~70ch editorial breakdown powered by Module 05 with Coordinator vs Technical mode toggle across all 11 evidence sections: summary, trigger cause, evidence table, input snapshot, calculations, thresholds, constraints checked, rejected alternatives, explicit uncertainties, recommended coordinator review steps, and full source provenance.

---

## F. Design Limitations & Accessibility Guardrails

- **Contrast Adjustments Over Supplied Accents**: Bright saffron (`#F2B84B`), apricot (`#FF9F6B`), and rose (`#F4A6B8`) fail WCAG AA normal-text contrast (`4.5:1`) if used as raw foreground text on white or paired directly with pale backgrounds. We preserved them cleanly in graphics, borders, and mesh tints while introducing darker plum-ochre foreground `#6F4504` (`7.46:1`) and deep persimmon `#A82D13` (`6.31:1`) for small status labels and alerts.
- **Composited Glass Contrast**: Dawn glass uses `rgba(255,255,255,0.72)` top / `0.48` bottom over softened mesh (`opacity: 0.28`), guaranteeing worst-case composited contrast `> 10:1` for primary ink `#2A1F2D` and `> 4.8:1` for muted ink `#5E4F63`.
- **Preferences Isolation**: `prefers-reduced-motion` and `prefers-reduced-transparency` are implemented independently via dedicated media queries, and `@media (forced-colors: active)` restores system `Canvas`/`CanvasText`/`Highlight` borders and removes decorative mesh/blur.
- **PDF Rendering Availability**: No heavy binary PDF engine (`reportlab`) is bundled to respect the `< 10 MB` repo limit; `/reports` reads backend `PdfCapabilityStatus` directly (`UNAVAILABLE_NO_DEPENDENCY`) and surfaces structured print-ready tables alongside real JSON and CSV downloads.
