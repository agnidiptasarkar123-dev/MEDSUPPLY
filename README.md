# MedSupply — Explainable Medicine Supply Intelligence Platform

[![License: MIT](https://img.shields.io/badge/License-MIT-6b3fa0.svg)](LICENSE)

MedSupply integrates nine deterministic healthcare supply-chain intelligence engines behind a security-hardened FastAPI REST backend (`/api/v1`) and a WCAG 2.2 AA-compliant React + TypeScript application designed with the **Dawn & Dusk** ("Calm Clinical Instrument") design system.

> [!NOTE]
> All operational recommendations, transfer proposals, procurement quantities, digital twin scenarios, and bottleneck analyses operate strictly on synthetic/simulated operational datasets and require explicit human approval before recording simulated logistics actions.

---

## Architecture Overview

1. **Module 01 — Forecasting (`backend/app/engine/forecasting/`)**: Simple Exponential Smoothing + Empirical Bayes weekday seasonality, 95% confidence bounds, and days-of-cover risk tiers (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `UNKNOWN`).
2. **Module 02 — Expiry & FEFO (`backend/app/engine/expiry/`)**: First-Expired-First-Out consumption simulation, demand sensitivity scenarios, and expiring batch alerts.
3. **Module 03 — Redistribution (`backend/app/engine/redistribution/`)**: Donor safety-stock protection, link capacity, minimum shelf-life checks, and greedy net-need transfer optimization.
4. **Module 04 — Procurement (`backend/app/engine/procurement/`)**: Authoritative three-scenario replenishment separation (Baseline No-Transfer, Committed Transfers Only, Conditional With Proposed Transfers) preventing duplicate orders, with supplier MOQ/multiple/cap rounding.
5. **Module 05 — Explainable AI (`backend/app/engine/decision_intelligence/`)**: Fact-registered deterministic explanations across 11 traceability sections linking every number to exact upstream formulas, provenance, thresholds, and uncertainties.
6. **Module 06 — Auth, RBAC, Workflows & Audit (`backend/app/core/security/`, `app/services/`)**: Argon2id password hashing, HttpOnly JWT + double-submit CSRF cookies, deny-by-default RBAC (`VIEWER`, `PHARMACIST`, `SUPPLY_MANAGER`, `ADMIN`), optimistic locking, live pre-approval revalidation, and tamper-evident SHA-256 hash-chained audit logs.
7. **Module 07 — Digital Twin (`backend/app/engine/digital_twin/`)**: Isolated read-only discrete-event What-If simulator supporting demand shocks, corridor/facility disruptions, supplier delays, stock loss, and hypothetical transfers/procurements compared against baseline.
8. **Module 08 — Network Bottleneck Intelligence (`backend/app/engine/network_intelligence/`)**: Multi-window directed graph connectivity, bridge vulnerability detection, supplier HHI concentration, and priority-indexed systemic risks.
9. **Module 09 — Reporting & Exports (`backend/app/engine/reporting/`)**: Unified cross-module reporting, RBAC-scoped filtering, deterministic JSON and formula-safe CSV exports, snapshot comparisons, and honest PDF capability detection (`PdfCapabilityStatus`).
10. **Phase 10 & Dawn/Dusk Integration (`backend/app/api/v1/`, `frontend/src/`)**: Versioned REST APIs + 12 lazy-loaded accessible routes featuring Dawn Light & Dusk Dark surfaces, self-hosted `Fraunces` and `Instrument Sans` WOFF2 typography, interactive dual-series time-series charts (`7D`/`1M`/`6M`/`1Y`/`CUSTOM` + UI-only simulation playback), split glassmorphism coordinator sign-in, ephemeral public `DEMO_REVIEWER` access when `DEMO_MODE=true`, `Asia/Kolkata` display timestamps paired with UTC storage, vector SVG brand identity (`frontend/public/assets/brand/`), and zero external CDN requests.

---

## Public Demo Portals & Admin-Approved Onboarding

- **Unified Role Demo Portals (`MEDSUPPLY_DEMO_MODE=true`)**: On the single login screen, evaluators can explore **Administrator / Auditor** (`DEMO_ADMIN`), **Supply Manager** (`DEMO_SUPPLY_MANAGER`), **Pharmacist** (`DEMO_PHARMACIST`, scoped to `FAC-B`), and **Viewer / Evaluator** (`DEMO_VIEWER`). Each role card calls `POST /api/v1/auth/demo-access`, generating short-lived Argon2id-hashed credentials (`Cache-Control: no-store`, 30-min TTL, HMAC-authenticated per-card regeneration revoking prior sessions). Every `DEMO_*` identity runs strictly inside its own `sandbox_id` and is blocked server-side (`403 SANDBOX_ISOLATION_VIOLATION`) from production users, real onboarding queues, or global engine settings.
- **Public Onboarding with Admin Approval**: External staff can click **Request an account** to submit access requests (`PENDING_ADMIN_APPROVAL`) with zero granted privileges until reviewed, role-confirmed, and approved by an authorized existing `ADMIN` in `/approvals-audit` (`User Access Requests`). Initial production `ADMIN` setup remains CLI/bootstrap-only (`python -m app.cli.bootstrap`).
- **No Privileged Credentials Exposed in UI**: Production Admin (`admin_demo`) and Supply Manager (`manager_demo`) passwords are configured strictly via CLI/environment variables (`MEDSUPPLY_*` in `.env.example`).

---

## Canonical Seeded Regional Challenge

The deterministic seed (`app.cli.seed_demo`, `seed=20260401`, anchored dynamically to `Asia/Kolkata` today or `MEDSUPPLY_DEMO_AS_OF_DATE`) initializes four regional facilities (`FAC-A` Metro General Depot, `FAC-B` North Valley Clinic, `FAC-C` East Ridge Hospital, `FAC-D` South River Outpost):
- **Medicine X (Amoxicillin 500 mg)**: `FAC-A = 5` (critical shortage), `FAC-B = 100` (`B-BX-NEAR` expiring +22d + `B-BX-LONG`, plus expired `B-BX-EXP` -3d excluded), `FAC-C = 20`. Triggers `FAC-B -> FAC-A` transfer (`LNK-B-A`).
- **Medicine Y (Insulin Glargine)**: `FAC-A = 80` (surplus), `FAC-B = 10`, `FAC-C = 15` (shortage).
- **Medicine Z (Oral Rehydration Salts)**: `FAC-A = 20`, `FAC-B = 15`, `FAC-C = 120` (surplus + near-expiry risk).

---

## Quick Start (Local Development)

### Prerequisites
- Python `>= 3.12` and `uv` (or `pip` inside `backend/.venv`)
- Node.js `>= 20` and `npm`

### 1. Backend Setup & Seeded Demo World

```bash
cd backend
uv sync --dev
export MEDSUPPLY_ENV=development
export MEDSUPPLY_DATABASE_URL="sqlite:///./medsupply_dev.db"
export MEDSUPPLY_JWT_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export MEDSUPPLY_CSRF_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export MEDSUPPLY_TRUSTED_ORIGINS="http://localhost:5173,http://127.0.0.1:5173"
export MEDSUPPLY_BOOTSTRAP_ADMIN_USER="admin_demo"
export MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD="SetYourStrongLocalPass2026!"

.venv/bin/python -m app.cli.seed_demo
.venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

Demo accounts provisioned by `app.cli.seed_demo` (passwords configured via `MEDSUPPLY_*` environment variables; see `.env.example`):
- `admin_demo` (`ADMIN`)
- `manager_demo` (`SUPPLY_MANAGER`)
- `pharm_fac_a` (`PHARMACIST`, scoped to `FAC-A`)
- `pharm_fac_b` (`PHARMACIST`, scoped to `FAC-B`)
- `viewer_demo` (`VIEWER`, read-only)

### 2. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

Visit `http://127.0.0.1:5173` (Vite proxies `/api/*` directly to `http://127.0.0.1:8000` so cookies remain same-origin).

---

## Verification Commands

- **Backend**: `cd backend && .venv/bin/ruff format --check . && .venv/bin/ruff check . && .venv/bin/mypy --strict app && .venv/bin/pytest -q`
- **Frontend Static + Build**: `cd frontend && npm run check:tokens && npm run format:check && npm run lint && npm run build`
- **Frontend Unit & Contrast Audit**: `cd frontend && CI=1 npm test`
- **Playwright E2E + Axe Accessibility**: `cd frontend && CI=1 npx playwright test`
- **Unified Adversarial Judge Suite**: `make evaluate` (or `make evaluate-fast` without Chromium E2E) — executes static checks, backend/frontend tests, secret/hygiene scans, and compiles [JUDGE_REPORT.md](docs/evaluation/JUDGE_REPORT.md) under provisional rubric gates.

---

## Known Limitations
- **PDF Report Export**: Reported honestly at runtime via `PdfCapabilityStatus`. In the default dependency profile without optional PDF rendering libraries, `/api/v1/reports/{id}/export/pdf` reports `UNAVAILABLE_NO_DEPENDENCY`; JSON export, formula-safe CSV export, and browser Print remain available.

---

## Documentation Index
- [API Integration Contract](docs/API_INTEGRATION.md)
- [Frontend Architecture](docs/FRONTEND_ARCHITECTURE.md)
- [Design System Specification (Dawn & Dusk)](docs/design-system-spec.md)
- [Design Decisions Log](docs/design-decisions.md)
- [Brand Identity Construction Sheet](docs/brand/medsupply-logo-construction.svg)
- [Accessibility Statement (WCAG 2.2 AA)](docs/ACCESSIBILITY_STATEMENT.md)
- [Deployment Guide](docs/DEPLOYMENT.md)

---

## License & Attributions

MedSupply's original application source code, documentation, and project-created SVG artwork are licensed under the **MIT License** ([LICENSE](LICENSE), Copyright © 2026 Agnidipta Sarkar).

- **What MIT permits**: Commercial use, modification, distribution, and private use of the original software.
- **Conditions**: Preserve the copyright notice and MIT permission notice across substantial portions of the Software; provided "AS IS" without warranty or liability.
- **Scope boundary**: The MIT software license does not grant trademark rights to the MedSupply name or brand marks, and third-party libraries or typography fonts retain their original licenses.
- **Third-Party Packages & Font Attributions**: See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) (preserving SIL Open Font License 1.1 notices for bundled `Fraunces` and `Instrument Sans`).
# MEDSUPPLY
