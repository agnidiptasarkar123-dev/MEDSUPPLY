# MedSupply Extreme Judge Protocol

> [!IMPORTANT]
> This evaluation protocol is strictly development-only (`tools/evaluation/`) and intentionally adversarial. It is not exposed on any public production frontend or API route.

## 1. Hackathon Source & Rubric Provenance
- **Problem Statement Context**: Verified from workspace documentation as *MedSupply — Explainable Medicine Supply Intelligence Platform* (`hack2skill — The Last-Mile Healthcare Crisis`, primary persona: Regional Healthcare Supply Coordinator).
- **Official Judging Rubric Check**: Repository audit of [README.md](../../README.md) and `docs/` confirmed **no official external hackathon scoring rubric file** is shipped in the repository. Per governance rules, `tools/evaluation/` uses a clearly labeled **Provisional 100-Point Internal Rubric** ([SCORING_RUBRIC.md](./SCORING_RUBRIC.md)) and lists every assumption explicitly.

## 2. Independent Adversarial Judge Panels (Judges A–G)
1. **Judge A — Problem Statement Alignment**: Verifies genuine stockout prevention, FEFO expiry protection, donor-safe redistribution, explainability, and demo clarity without distracting filler.
2. **Judge B — Healthcare Supply Domain**: Audits deterministic algorithms across Modules 01–09 (SES forecasting, FEFO math, donor reserve bounds, Scenario A/B/C procurement, 11-section trace facts, HHI/component reconciliation).
3. **Judge C — Software Architecture & Code Quality**: Audits strict mypy typing (`app/`), Ruff formatting/lint, broad TypeScript `any` casts, unjustified `# type: ignore`, suppressed lint rules, dead code, modularity, and Schema strictness.
4. **Judge D — Security Red Team**: Attempts privilege escalation, cross-facility access, unapproved registration login, self-approval, cross-sandbox access, expired/revoked token reuse, CSRF bypass, tampered regeneration handles, and workflow race conditions.
5. **Judge E — Accessibility & Inclusive Design**: Verifies mouse-free keyboard flows, WCAG 2.2 AA contrast audit, `@axe-core/playwright` scans across routes and viewports (`320px`, `390px`, `768px`, `1440px`), reduced motion/transparency, forced colors, and chart table alternatives.
6. **Judge F — Reliability & Testing**: Exercises full backend suite (`pytest` + Hypothesis property tests), Vitest suite, Playwright E2E suite, concurrency (`expected_version`), timezone boundaries (`Asia/Kolkata` + UTC), and error redaction.
7. **Judge G — Remote Evaluator Demo Experience**: Executes a fresh unauthenticated browser journey verifying discovery, role selection across all 4 portal cards (`DEMO_ADMIN`, `DEMO_SUPPLY_MANAGER`, `DEMO_PHARMACIST`, `DEMO_VIEWER`), regeneration, registration submission, and logout/switch without private owner credentials.

## 3. Verdict Criteria
- **`GO`**: Zero Mandatory Fail Gates triggered AND all checks verified (including deployed cloud verification).
- **`CONDITIONAL GO`**: Zero Mandatory Fail Gates triggered locally, all code/security/accessibility/E2E gates verified on localhost, and remaining items are exclusively environment-dependent cloud deployment checks listed as `UNVERIFIED`.
- **`NO-GO`**: Any Mandatory Fail Gate triggered OR any required backend/frontend/security/lint/type/build/E2E check fails.
