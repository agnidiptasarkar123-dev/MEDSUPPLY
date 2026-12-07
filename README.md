
# MedSupply

## Explainable Medicine Supply Intelligence Platform

**MedSupply** is a healthcare supply-chain decision-support platform for regional coordinators. It brings medicine inventory, demand forecasting, batch expiry, redistribution, procurement, decision evidence, network risk, simulation and reporting into one role-aware application.

The platform is designed around a practical last-mile question:

> How can a regional healthcare network identify medicine shortages early, use available stock safely, reduce avoidable expiry and make supply decisions that people can inspect and approve?

MedSupply combines nine deterministic supply-chain intelligence engines behind a versioned FastAPI backend and a React + TypeScript application. The system exposes operational recommendations with their supporting evidence and keeps human approval in the workflow for simulated logistics actions.

| Resource | Link |
|---|---|
| **Live application** | [medsupply-agnidipta-sarkar.vercel.app](https://medsupply-agnidipta-sarkar.vercel.app/) |
| **GitHub repository** | [agnidiptasarkar123-dev/MEDSUPPLY](https://github.com/agnidiptasarkar123-dev/MEDSUPPLY) |
| **API health** | [Production API health through the Vercel proxy](https://medsupply-agnidipta-sarkar.vercel.app/api/v1/health) |

> **Demo and data notice**  
> The public challenge environment uses synthetic, seeded operational data. Facilities, medicine quantities, forecasts, transfer proposals, procurement suggestions, network findings and simulation scenarios are examples for exploring the software. They are not live hospital data, medical advice, clinical guidance or real logistics instructions. No real medicine transfer or purchase is executed by the demo. Workflow actions are simulated and require the applicable human approval steps.

---

## Contents

- [Problem and approach](#problem-and-approach)
- [What MedSupply provides](#what-medsupply-provides)
- [Platform modules](#platform-modules)
  - [Module 01 — Demand forecasting and stockout risk](#module-01--demand-forecasting-and-stockout-risk)
  - [Module 02 — Expiry, batch monitoring and FEFO](#module-02--expiry-batch-monitoring-and-fefo)
  - [Module 03 — Redistribution planning](#module-03--redistribution-planning)
  - [Module 04 — Procurement intelligence](#module-04--procurement-intelligence)
  - [Module 05 — Decision reasoning and explainability](#module-05--decision-reasoning-and-explainability)
  - [Module 06 — Identity, permissions, workflows and audit](#module-06--identity-permissions-workflows-and-audit)
  - [Module 07 — Digital Twin simulation](#module-07--digital-twin-simulation)
  - [Module 08 — Network bottleneck intelligence](#module-08--network-bottleneck-intelligence)
  - [Module 09 — Reporting and exports](#module-09--reporting-and-exports)
- [Application views](#application-views)
- [Demo network and seeded scenario](#demo-network-and-seeded-scenario)
- [Typical operational workflow](#typical-operational-workflow)
- [Architecture](#architecture)
- [Technology stack](#technology-stack)
- [Design system and accessibility](#design-system-and-accessibility)
- [Security model](#security-model)
- [API overview](#api-overview)
- [Local development](#local-development)
- [Environment configuration](#environment-configuration)
- [Testing and verification](#testing-and-verification)
- [Deployment](#deployment)
- [Known limitations](#known-limitations)
- [Repository layout](#repository-layout)
- [Project documentation](#project-documentation)
- [License and third-party notices](#license-and-third-party-notices)

---

## Problem and approach

A shortage at one facility can coexist with usable stock elsewhere in the same region. At the same time, transferring every available unit is unsafe: the donor facility needs a protected reserve, the receiving facility needs enough stock to cover its demand, transport takes time and a batch may expire before it can be used.

Procurement adds another layer. A purchase recommendation must account for existing stock, committed transfers, proposed transfers and supplier ordering rules. Without clear separation, the same shortage can be counted twice and create duplicate orders.

MedSupply models these decisions as connected but separately inspectable steps:

1. Observe inventory and batch-level stock.
2. Estimate demand and days of cover.
3. Identify shortage and expiry exposure.
4. Evaluate whether a safe transfer is possible.
5. Calculate procurement under explicitly separated scenarios.
6. Show the source facts, formulas, thresholds and uncertainty behind a recommendation.
7. Route state-changing workflow actions through authorization, revalidation and human approval.
8. Compare possible disruptions in an isolated simulation and report network-level findings.

The engines use deterministic rules and calculations. The platform is designed to make recommendations explainable and reviewable rather than presenting an opaque generated answer as an operational decision.

---

## What MedSupply provides

- Regional stock visibility across facilities and medicines.
- Batch-level inventory, expiry alerts and FEFO projections.
- Demand forecasts, prediction bounds, days-of-cover metrics and stockout risk tiers.
- Donor-protected transfer proposals with route, capacity, shelf-life and recipient checks.
- Procurement suggestions that distinguish baseline, committed-transfer and conditional-transfer scenarios.
- Evidence bundles that trace recommendations to upstream facts, formulas and thresholds.
- Human-gated transfer and procurement workflows with concurrency checks and live revalidation.
- Read-only Digital Twin scenarios for demand, facility, corridor, supplier and stock disruptions.
- Directed network analysis for corridor vulnerability, connectivity and supplier concentration.
- RBAC-scoped reports, JSON exports, formula-safe CSV exports and honest PDF capability reporting.
- Separate administrator, supply manager, pharmacist and viewer demo portals.
- Dawn (light) and Dusk (dark) themes, responsive navigation and accessibility-oriented controls.

---

# Platform modules

## Module 01 — Demand forecasting and stockout risk

**Purpose:** Estimate future medicine demand, project stock coverage and surface likely shortages early.

**Engine location:** `backend/app/engine/forecasting/`  
**API family:** `/api/v1/forecasts` and dashboard time-series endpoints.

### What it does

- Uses Simple Exponential Smoothing (SES) for the baseline demand forecast.
- Applies Empirical Bayes weekday seasonality to account for recurring day-of-week demand differences.
- Produces 95% prediction bounds so the interface can show a range rather than a single falsely precise future value.
- Combines forecast demand with usable inventory and expected receipts to calculate days of cover and projected stock movement.
- Assigns deterministic risk tiers: `CRITICAL`, `HIGH`, `MEDIUM`, `LOW` or `UNKNOWN`.
- Exposes the selected facility-and-medicine trajectory, forecast horizon and supporting data table.

### What the user sees

The Predictions view provides facility and medicine filters, usable stock, expected daily demand, days of cover, observation coverage and a demand trajectory with forecast bounds. The Overview dashboard also surfaces priority shortage risks and a cross-module summary. Its time-series API supports daily `7D` and `1M` windows, custom daily ranges, and monthly `6M` and `1Y` aggregation. The dashboard distinguishes observed demand, forecast demand, confidence bounds, stock trajectory and receipts.

### Why it matters

A coordinator can see which facility–medicine combinations need attention, how much history supports the forecast and when current stock is expected to run out. The prediction is a planning signal; a person still reviews the evidence and chooses the next action.

---

## Module 02 — Expiry, batch monitoring and FEFO

**Purpose:** Reduce avoidable medicine wastage while keeping batch selection aligned with expiry dates.

**Engine location:** `backend/app/engine/expiry/`  
**API family:** `/api/v1/expiry`, `/api/v1/inventory` and `/api/v1/inventory/batches`.

### What it does

- Tracks medicine inventory at batch level rather than treating all units as one undifferentiated quantity.
- Applies **FEFO — First-Expired, First-Out** ordering when projecting consumption.
- Distinguishes usable stock from expired stock. Expired units are excluded from usable inventory calculations.
- Projects batch consumption against demand and highlights batches approaching expiry.
- Supports demand-sensitivity scenarios and wastage sensitivity bounds.
- Exposes batch alerts and reservation breakdowns for inventory review.

### What the user sees

The Inventory view provides paginated inventory and batch-level detail. Expiry & Wastage presents FEFO projections, expiry exposure and demand-sensitive wastage information.

### Why it matters

A facility may have stock on hand but still face a shortage if the remaining units are expired, reserved or likely to expire before consumption. Batch-level visibility helps coordinators distinguish nominal stock from usable stock.

---

## Module 03 — Redistribution planning

**Purpose:** Find feasible transfers from facilities with safe surplus to facilities with unmet need.

**Engine location:** `backend/app/engine/redistribution/`  
**API family:** `/api/v1/redistribution/proposals` and `/api/v1/redistribution/workflows/...`.

### What it does

- Calculates net recipient need rather than transferring stock based only on a raw shortage number.
- Protects donor safety stock and the configured protection horizon before identifying transferable surplus.
- Checks route or corridor capacity and transit time.
- Checks minimum remaining shelf life so a batch is not proposed when it is unsuitable for the journey or recipient use window.
- Uses a deterministic greedy net-need allocation process to match available donor stock to recipient requirements.
- Prioritizes FEFO-aware batches and estimates wastage avoided when eligible near-expiry stock can be used safely.
- Produces proposals with donor, recipient, medicine, batch, quantity, corridor, transit and recipient-impact information.

### What the user sees

The Redistribution Planner shows proposed transfers, shortage addressed, wastage avoided and active workflow counts. A transfer protection trace explains donor reserve calculations, recipient stock at arrival, transport feasibility and expiry mitigation.

### Human approval

A proposal is not the same as a completed transfer. The workflow is separately queued and managed through Module 06. Before approval, the backend revalidates the proposal against current state. Authorized users can move a workflow through the supported review, approval, rejection, dispatch and completion transitions.

---

## Module 04 — Procurement intelligence

**Purpose:** Calculate replenishment recommendations without double-counting stock or transfer activity.

**Engine location:** `backend/app/engine/procurement/`  
**API family:** `/api/v1/procurement/suggestions` and `/api/v1/procurement/workflows/...`.

### Three explicitly separated scenarios

| Scenario | Meaning |
|---|---|
| **A — Baseline / No Transfer** | Replenishment calculated without assuming redistribution. |
| **B — Committed Transfers Only** | Replenishment calculated after accounting for transfers that are already committed. |
| **C — Conditional / With Proposed Transfers** | A conditional view that includes proposed transfers, clearly separated from committed supply. |

The separation prevents a proposed transfer from being treated as guaranteed stock and helps prevent duplicate purchase recommendations.

### What it does

- Calculates replenishment need using the applicable scenario.
- Applies supplier constraints such as minimum order quantity (MOQ), order multiples and configured cap rounding.
- Keeps committed and conditional transfer assumptions distinguishable in the output.
- Exposes the recommendation and its supporting evidence for review.
- Routes purchase workflow transitions through Module 06, including approve, reject, mark ordered and mark received.

### What the user sees

The Procurement view lets an authorized user inspect recommended replenishment and its scenario assumptions before initiating an approval workflow.

---

## Module 05 — Decision reasoning and explainability

**Purpose:** Make operational recommendations inspectable, with each important value connected to the facts and calculations that produced it.

**Engine location:** `backend/app/engine/decision_intelligence/`  
**API family:** `/api/v1/explanations/{entity_type}/{entity_id}`.

### What it does

- Builds deterministic, fact-registered evidence bundles for stockout, expiry, redistribution, procurement and network findings.
- Organizes evidence into 11 traceability sections.
- Links displayed values to upstream formulas, source facts, provenance, thresholds and uncertainty notes.
- Keeps baseline metrics, proposed actions, committed transfers, conditional procurement and counterfactual simulation results distinguishable.
- Supports evidence inspection from relevant operational views.

### What the user sees

Decision Reasoning presents the explanation associated with a selected recommendation or finding. Users can inspect why a risk was raised, which assumptions were applied and which upstream values contributed to the outcome.

### Design principle

MedSupply's decision reasoning is deterministic and evidence-linked. It should not be interpreted as a generative AI model making autonomous clinical or logistics decisions.

---

## Module 06 — Identity, permissions, workflows and audit

**Purpose:** Ensure that users can perform only the actions permitted for their role and that high-impact workflow changes are reviewed and recorded.

**Implementation areas:** `backend/app/core/security/`, `backend/app/services/` and the API workflow routes.  
**API family:** `/api/v1/auth`, `/api/v1/users`, `/api/v1/audit-log`, redistribution workflows and procurement workflows.

### Authentication and session controls

- Password verification uses Argon2id.
- Authentication uses signed JWTs in HttpOnly cookies rather than storing JWTs in browser local storage.
- Sessions are persisted server-side.
- Mutating requests use signed double-submit CSRF protection through `X-CSRF-Token`.
- The backend checks request `Origin` / `Referer` against trusted origins.
- Production mode requires strong signing secrets and explicit HTTPS trusted origins.

### Role-based access control

| Role | Intended access |
|---|---|
| `VIEWER` | Read-only regional overview and permitted reporting views. |
| `PHARMACIST` | Facility-scoped inventory and operational views for the assigned facility. Cross-facility access is denied. |
| `SUPPLY_MANAGER` | Review and transition authorized transfer and procurement workflows. Administrative settings and audit administration are denied. |
| `ADMIN` | Manage users, settings, access requests, audit verification and simulator administration. Separation of duties prevents an administrator from approving clinical transfer or procurement workflows. |

The backend enforces permissions and facility boundaries. Hiding a frontend control is not treated as an authorization boundary.

### Workflow governance

- Transfer and procurement actions are represented as workflows with explicit states.
- Optimistic concurrency checks prevent stale updates from silently overwriting a newer workflow state.
- Before approval, the backend revalidates the live Module 03 transfer proposal or Module 04 procurement Scenario B assumptions.
- Supported transfer actions include `approve`, `reject`, `dispatch` and `complete`.
- Supported procurement actions include `approve`, `reject`, `mark-ordered` and `mark-received`.

### Audit trail

- Audit entries are append-only and linked using SHA-256 hashes.
- The audit verification operation checks the sequence and hash-chain integrity.
- The Approvals & Audit view includes access-request review, role-permission information, transfer and order approvals, and hash-chain verification.

### Demo portals and onboarding

When `MEDSUPPLY_DEMO_MODE=true`, the login page can expose four isolated demo portals:

| Demo portal | Display name | Scope |
|---|---|---|
| `DEMO_ADMIN` | Administrator / Auditor | Demonstrates administrative and audit screens inside a demo sandbox. |
| `DEMO_SUPPLY_MANAGER` | Supply Manager | Demonstrates regional shortage, transfer and procurement workflows. |
| `DEMO_PHARMACIST` | Pharmacist | Demonstrates facility-scoped inventory; the public challenge portal is scoped to `FAC-B`. |
| `DEMO_VIEWER` | Viewer / Evaluator | Demonstrates read-only regional views. |

Demo identities are sandbox-isolated. The demo-access flow uses short-lived credentials, a 30-minute default TTL, `Cache-Control: no-store`, quota/rate controls and per-card regeneration that invalidates the previous session for that card. Demo identities cannot cross into production users, real onboarding queues or global engine settings.

A separate public reviewer flow can provision an ephemeral, read-only `DEMO_REVIEWER` identity through `POST /api/v1/auth/demo-access` when demo mode is enabled. It is time-bounded and cannot approve or reject workflows, manage users, change settings or reset the simulator baseline.

External staff can request an account. Such requests remain pending with no granted privileges until an authorized administrator reviews and approves the request. Initial production administrator creation is a CLI/bootstrap operation, not a public sign-up action.

---

## Module 07 — Digital Twin simulation

**Purpose:** Explore hypothetical operational disruptions without changing the baseline operational dataset.

**Engine location:** `backend/app/engine/digital_twin/`  
**API family:** `/api/v1/simulations/...`.

### Scenario types

The isolated discrete-event simulator supports what-if scenarios involving:

- Demand shocks.
- Facility disruptions.
- Corridor or route disruptions.
- Supplier delays.
- Stock loss.
- Hypothetical transfers.
- Hypothetical procurements.

### What it does

- Starts from a baseline snapshot.
- Runs a hypothetical scenario in an isolated simulation context.
- Returns scenario results for inspection and comparison against baseline.
- Keeps simulation outcomes separate from real or seeded operational workflow state.
- Supports comparing simulation runs.

### What the user sees

Simulation Lab provides baseline inspection, scenario configuration, run history and comparison views. Simulation output is counterfactual planning information; it does not dispatch a transfer, place an order or mutate the operational baseline.

---

## Module 08 — Network bottleneck intelligence

**Purpose:** Identify structural weaknesses in the regional supply network that may amplify local stock problems.

**Engine location:** `backend/app/engine/network_intelligence/`  
**API family:** `/api/v1/network/overview`.

### What it does

- Models facilities and transit relationships as a directed graph.
- Evaluates graph connectivity across multiple analysis windows.
- Detects bridge or single-route corridor vulnerabilities.
- Highlights isolated nodes and fragmented regional subgraphs.
- Calculates supplier concentration using the Herfindahl–Hirschman Index (HHI).
- Identifies medicines with single-supplier dependency and persistent shortage dependencies.
- Produces priority-indexed bottleneck findings.

### What the user sees

Network Health presents topology, nodes, edges and ranked findings. Findings can be filtered by severity and inspected alongside the relevant network evidence. A network finding is a structural risk indicator, not proof that a real-world route is currently disrupted.

---

## Module 09 — Reporting and exports

**Purpose:** Generate cross-module reports that can be reviewed, compared and exported within the user's permissions.

**Engine location:** `backend/app/engine/reporting/`  
**API family:** `/api/v1/reports/...`.

### What it does

- Generates unified reports from the platform's operational modules.
- Applies role-based and facility-scoped filtering.
- Stores report snapshots for later inspection.
- Compares snapshots to show changes between reporting periods.
- Provides sanitized JSON exports.
- Provides formula-safe CSV exports to reduce spreadsheet formula-injection risk.
- Reports PDF rendering availability through an explicit capability status rather than claiming PDF export exists when its dependency is absent.

### What the user sees

Reports supports report generation, report history, snapshot comparison and the available export formats. If the optional PDF rendering dependency is not installed, the API reports `UNAVAILABLE_NO_DEPENDENCY`; JSON and CSV remain separate supported export paths, and browser Print may be used where appropriate.

---

# Application views

The frontend presents the engines through 12 authenticated operational views, in addition to the sign-in, onboarding and fallback routes.

| View | Main purpose | Connected engine or service |
|---|---|---|
| **Overview** | Regional command view, priority watch, cross-module metrics, time-series and actionable queues. | Dashboard aggregation; Modules 01–08 |
| **Inventory** | Facility/medicine inventory, batches, reservations and usable stock. | Module 02 and inventory services |
| **Predictions** | Demand forecasts, confidence bounds, days of cover and stockout alerts. | Module 01 |
| **Expiry & Wastage** | Batch expiry, FEFO projection and wastage sensitivity. | Module 02 |
| **Redistribution** | Donor/recipient proposals, corridor feasibility and transfer protection. | Module 03 with Module 06 workflows |
| **Procurement** | Scenario-separated replenishment suggestions and order workflow. | Module 04 with Module 06 workflows |
| **Decision Reasoning** | Evidence, formulas, provenance, thresholds and uncertainty. | Module 05 |
| **Simulation Lab** | Isolated what-if scenarios and baseline comparisons. | Module 07 |
| **Network Health** | Network topology, corridor risks, fragmentation and supplier concentration. | Module 08 |
| **Reports** | Report generation, comparison and exports. | Module 09 |
| **Approvals & Audit** | Access requests, approval queues, role permissions, audit records and hash verification. | Module 06 |
| **Settings** | Authorized platform and engine settings. | Module 06 and configuration services |

---

# Demo network and seeded scenario

The deterministic demo seed initializes a four-facility regional network. The default seed is `20260401`; its as-of date is anchored dynamically to the `Asia/Kolkata` date unless `MEDSUPPLY_DEMO_AS_OF_DATE` is supplied.

| Facility ID | Demo facility |
|---|---|
| `FAC-A` | Metro General Depot |
| `FAC-B` | North Valley Clinic |
| `FAC-C` | East Ridge Hospital |
| `FAC-D` | South River Outpost |

The canonical scenario includes three example medicines:

| Medicine | Example distribution in the canonical seed | What it demonstrates |
|---|---|---|
| **Medicine X — Amoxicillin 500 mg** | `FAC-A` begins with 5 units; `FAC-B` has 100 units across near-expiry and longer-dated batches; `FAC-C` has 20 units. An expired batch at `FAC-B` is excluded from usable inventory. | Critical shortage, forecast risk, donor protection, batch-aware transfer and expiry-aware allocation. |
| **Medicine Y — Insulin Glargine** | `FAC-A` has 80 units, `FAC-B` has 10 and `FAC-C` has 15. | Surplus at one facility alongside low stock/shortage at others. |
| **Medicine Z — Oral Rehydration Salts** | `FAC-A` has 20 units, `FAC-B` has 15 and `FAC-C` has 120 units, including surplus and near-expiry exposure. | Redistribution and FEFO-aware wastage mitigation. |

These values describe the canonical synthetic seed, not live inventory. The seed is intended to make the core flows discoverable when a reviewer opens the application.

---

# Typical operational workflow

A reviewer can explore the system in the following sequence:

1. **Open Overview.** Review the regional summary, priority watch and actionable intervention queue.
2. **Inspect a shortage.** Open Predictions and select a facility–medicine pair. Review usable stock, expected demand, days of cover and the forecast interval.
3. **Inspect inventory quality.** Open Inventory and Expiry & Wastage to check batches, reservations, expiry dates and FEFO projections.
4. **Evaluate redistribution.** Open Redistribution. Inspect the proposed donor and recipient, protected donor reserve, route capacity, transit time, recipient stock at arrival and shelf-life feasibility.
5. **Read the evidence.** Open the associated reasoning to see the facts, formulas, provenance, thresholds and uncertainties behind the proposal.
6. **Review replenishment.** Open Procurement and compare the baseline, committed-transfer and conditional-transfer scenarios before any order workflow is advanced.
7. **Use workflow controls.** An authorized supply manager reviews or transitions a workflow; the backend checks permissions, concurrency and current engine results again before approval.
8. **Explore counterfactuals.** Open Simulation Lab to test a hypothetical disruption without changing baseline data.
9. **Inspect systemic risk.** Open Network Health to review corridor dependencies, fragmentation and supplier concentration.
10. **Generate a report.** Open Reports to generate and compare an RBAC-scoped snapshot and use the available export format.
11. **Inspect governance.** An administrator can review account requests and audit integrity in Approvals & Audit.

All actions in the public demo operate against synthetic sandbox data.

---

# Architecture

```text
┌───────────────────────────────────────────────────────────────┐
│                  React 19 + TypeScript SPA                     │
│                                                               │
│  Overview · Inventory · Predictions · Expiry · Redistribution │
│  Procurement · Decision Reasoning · Simulation · Network       │
│  Reports · Approvals & Audit · Settings                        │
│                                                               │
│  AuthContext · ThemeContext · Typed API client · Accessible UI │
└──────────────────────────────┬────────────────────────────────┘
                               │ same-origin /api/v1 requests
                               │ HttpOnly cookie + CSRF header
┌──────────────────────────────▼────────────────────────────────┐
│                     FastAPI application                        │
│                                                               │
│  Versioned API · Validation · Authentication · RBAC           │
│  Facility scoping · Request IDs · Error envelope              │
└──────────────┬────────────────────────────────────────────────┘
               │
┌──────────────▼────────────────────────────────────────────────┐
│                 Application services and engines               │
│                                                               │
│ Forecasting │ Expiry/FEFO │ Redistribution │ Procurement       │
│ Decision intelligence │ Workflows/audit │ Digital Twin         │
│ Network intelligence │ Reporting                            │
└──────────────┬────────────────────────────────────────────────┘
               │
┌──────────────▼────────────────────────────────────────────────┐
│               SQLAlchemy persistence layer                    │
│              SQLite in the public demo setup                  │
└───────────────────────────────────────────────────────────────┘
```

### Backend

- Python `>=3.12,<3.13`.
- FastAPI application factory exposed as `app.main:create_app`.
- Versioned routes under `/api/v1`.
- Pydantic v2 schemas and SQLAlchemy 2.x persistence.
- Separate engine packages for forecasting, expiry, redistribution, procurement, decision intelligence, digital twin, network intelligence and reporting.
- Shared security, workflow and service layers.
- UTC timestamps in API/storage with an explicit display-timezone field; the configured display timezone defaults to `Asia/Kolkata`.

### Frontend

- React 19 with strict TypeScript.
- Vite 6 build and development server.
- React Router v7 and route-based lazy loading.
- Typed API wrappers around a cookie-authenticated `fetch` client.
- Server-verified authentication hydration through `/api/v1/auth/me`.
- Persistent Dawn/Dusk theme selection.
- Vitest and React Testing Library for component tests; Playwright and axe-core for browser/accessibility checks.

### Request and response conventions

All API routes use a uniform response envelope. Successful responses contain `success`, `data`, `request_id` and `meta`; errors contain a structured `error` object and request ID. Error responses do not expose stack traces or secrets.

Example success response:

```json
{
  "success": true,
  "data": {},
  "request_id": "REQ-...",
  "meta": {
    "request_id": "REQ-...",
    "pagination": null
  }
}
```

Example error response:

```json
{
  "success": false,
  "error": {
    "code": "FORBIDDEN",
    "message": "The requested action is not permitted.",
    "details": {}
  },
  "request_id": "REQ-...",
  "meta": {
    "request_id": "REQ-...",
    "pagination": null
  }
}
```

---

# Technology stack

| Layer | Technologies |
|---|---|
| Frontend framework | React 19, TypeScript |
| Frontend build | Vite 6 |
| Routing | React Router v7 |
| Icons | Lucide React |
| Styling | CSS custom properties, modular tokens, Dawn & Dusk themes, glass surfaces |
| Typography | Self-hosted Fraunces and Instrument Sans WOFF2 fonts |
| Backend framework | FastAPI, Uvicorn |
| Backend language | Python 3.12 |
| Validation | Pydantic v2 |
| ORM / persistence | SQLAlchemy 2.x; SQLite in the current demo configuration |
| Numerical work | NumPy |
| Authentication | PyJWT and Argon2id (`argon2-cffi`) |
| Backend tests and quality | pytest, pytest-cov, Hypothesis, Ruff, mypy |
| Frontend tests and quality | Vitest, React Testing Library, Playwright, axe-core, ESLint, Prettier |
| Deployment | Vercel frontend, Render API service |

---

# Design system and accessibility

MedSupply uses the **Dawn & Dusk** design system, described in the project as a **Calm Clinical Instrument**. The intent is to make operational data readable during long review sessions without hiding evidence or uncertainty behind decorative visual effects.

### Dawn and Dusk themes

- **Dawn:** warm alabaster/oat surfaces with restrained orchid accents.
- **Dusk:** deep mulberry and raised-plum surfaces with a soft orchid accent.
- Both themes share the same spacing, typography, status, elevation and component tokens.
- Glass styling is used for navigation and selected overlays; primary data panels remain sufficiently opaque for readable tables, charts and metrics.
- Status is communicated with text, icons and shape/border cues rather than color alone.

### Design implementation

- CSS custom properties are organized into token, theme, typography, glass, motion and global-style layers.
- A 4 px base spacing scale and named page, inner-surface, pill and hero radii keep layouts consistent.
- Self-hosted **Fraunces** is used for display headings; **Instrument Sans** is used for interface text and numerical tables. No external font CDN is needed.
- Numeric values use tabular alignment for easier scanning of stock, quantities, percentages and days of cover.
- The token-check script rejects un-tokenized color drift and emoji in the interface.
- The floating navigation rail adapts to a mobile bottom capsule and menu drawer at viewports of 900 px or narrower.

### Accessibility measures

The project's accessibility target is **WCAG 2.2 Level AA**. Implemented measures include:

- Keyboard-operable navigation, filters, dialogs and interactive chart/network controls.
- A skip-to-main-content link and semantic page landmarks.
- Dialog focus trapping, Escape dismissal and focus restoration.
- Visible focus indicators and status labels that do not rely on color alone.
- Accessible chart titles/labels and a `View Data Table` alternative for chart information.
- Contrast verification across both themes, opaque surfaces, glass layers and ambient mesh overlays. The accessibility documentation reports 57/57 palette checks passing the configured text and control-border contrast thresholds.
- Responsive navigation and keyboard shortcuts, including `?` for the shortcuts dialog.

See [`docs/ACCESSIBILITY_STATEMENT.md`](docs/ACCESSIBILITY_STATEMENT.md), [`docs/design-system-spec.md`](docs/design-system-spec.md) and [`docs/design-decisions.md`](docs/design-decisions.md) for the project's design and accessibility records.

---

# Security model

Security is enforced by the backend as well as represented in the interface.

- **Argon2id password hashing:** Password verification uses a dedicated password-hashing algorithm.
- **HttpOnly authentication cookies:** JWTs are kept out of `localStorage` and `sessionStorage`.
- **Server-persisted sessions:** The backend maintains session records and checks session state.
- **CSRF protection:** Mutating requests use a signed double-submit token sent in `X-CSRF-Token`.
- **Origin validation:** The backend validates `Origin` / `Referer` against configured trusted origins.
- **Production secret checks:** JWT and CSRF signing secrets must each be at least 32 characters; weak placeholder values are rejected.
- **Secure production cookies and HSTS:** Production configuration enforces secure-cookie and HSTS behavior behind HTTPS.
- **Deny-by-default RBAC:** Unlisted or unauthorized actions are denied.
- **Facility isolation:** Pharmacist access is constrained to the assigned facility.
- **Sandbox isolation:** Demo users are scoped to a sandbox and cannot access production identities or global engine settings.
- **Concurrency protection:** Workflow changes use optimistic locking and are revalidated against current engine state before approval.
- **Tamper-evident audit:** Audit records are append-only and linked with SHA-256 hashes.
- **Safe exports:** CSV output is formula-safe and report access is scoped to the user's permissions.
- **No-store demo credentials:** Public demo credential responses use `Cache-Control: no-store`.

MedSupply is a challenge/demo application. Its current SQLite deployment and synthetic dataset are not a production healthcare hosting configuration. A production deployment would need a durable database, operational backup/recovery, monitoring, secrets management, organizational security review and the relevant healthcare/privacy compliance work.

---

# API overview

The API integration contract is documented in [`docs/API_INTEGRATION.md`](docs/API_INTEGRATION.md). The primary route groups are:

| Area | Methods and routes | Purpose |
|---|---|---|
| Health | `GET /api/v1/health` | Database readiness, regional seed state and PDF capability. |
| Authentication | `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, `GET /api/v1/auth/csrf`, `POST /api/v1/auth/logout`, `POST /api/v1/auth/change-password` | Sign-in, session hydration, CSRF, sign-out and password change. |
| Demo access | `GET /api/v1/auth/demo-config`, `POST /api/v1/auth/demo-access` | Demo availability and ephemeral reviewer access. |
| Dashboard | `GET /api/v1/dashboard/summary`, `GET /api/v1/dashboard/timeseries` | Cross-module summary and selected time-series. |
| Inventory | `GET /api/v1/inventory`, `GET /api/v1/inventory/batches` | Paginated inventory and batch/reservation detail. |
| Forecasts | `GET /api/v1/forecasts`, `GET /api/v1/forecasts/{facility_id}/{medicine_id}` | Forecasts and facility–medicine detail. |
| Expiry | `GET /api/v1/expiry` | FEFO projections, batch alerts and wastage bounds. |
| Redistribution proposals | `GET /api/v1/redistribution/proposals`, `POST /api/v1/redistribution/proposals/{proposal_id}/workflows` | Transfer proposals and workflow creation. |
| Redistribution workflows | `GET/POST /api/v1/redistribution/workflows/{...}` | Read and transition transfer workflows. |
| Procurement suggestions | `GET /api/v1/procurement/suggestions`, `POST /api/v1/procurement/suggestions/{suggestion_id}/workflows` | Scenario A/B/C procurement suggestions and workflow creation. |
| Procurement workflows | `GET/POST /api/v1/procurement/workflows/{...}` | Read and transition procurement workflows. |
| Explanations | `GET /api/v1/explanations/{entity_type}/{entity_id}` | Evidence bundles for supported finding types. |
| Digital Twin | `GET /api/v1/simulations/baseline`, `GET /api/v1/simulations/runs`, `POST /api/v1/simulations/run`, `POST /api/v1/simulations/compare` | Baseline, simulation runs and comparisons. |
| Network | `GET /api/v1/network/overview` | Nodes, edges and ranked bottleneck findings. |
| Reports | `GET /api/v1/reports`, `POST /api/v1/reports/generate`, `GET /api/v1/reports/compare`, `GET /api/v1/reports/{id}` | Generate, list, inspect and compare reports. |
| Report exports | `GET /api/v1/reports/{id}/export/{json\|csv\|pdf}` | Export in an available format. |
| Settings and users | `GET/PATCH /api/v1/settings`, `GET/POST/PATCH /api/v1/users` | Authorized settings and user administration. |
| Audit and simulator administration | `GET /api/v1/audit-log`, `GET /api/v1/audit-log/verify`, `POST /api/v1/simulator/reset` | Audit inspection, integrity verification and authorized reset. |

The API contract lists the exact request/response behavior and role boundaries. See [`docs/API_INTEGRATION.md`](docs/API_INTEGRATION.md) before integrating another client.

---

# Local development

## Prerequisites

- Python `>=3.12,<3.13`.
- [`uv`](https://docs.astral.sh/uv/) for backend dependency management.
- Node.js `>=20` and npm.
- Git.

## 1. Clone the repository

```bash
git clone https://github.com/agnidiptasarkar123-dev/MEDSUPPLY.git
cd MEDSUPPLY
```

## 2. Set up the backend

```bash
cd backend
uv sync --dev
```

Set the local runtime variables. Generate fresh signing secrets instead of reusing the example placeholders:

```bash
export MEDSUPPLY_ENV=development
export MEDSUPPLY_DATABASE_URL="sqlite:///./medsupply_dev.db"
export MEDSUPPLY_JWT_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export MEDSUPPLY_CSRF_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export MEDSUPPLY_TRUSTED_ORIGINS="http://localhost:5173,http://127.0.0.1:5173"
export MEDSUPPLY_BOOTSTRAP_ADMIN_USER="admin_demo"
export MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD="REPLACE_WITH_A_STRONG_LOCAL_PASSPHRASE"
```

Seed the synthetic regional scenario and start the API:

```bash
uv run python -m app.cli.seed_demo
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

The API is available at `http://127.0.0.1:8000`. The readiness endpoint is `http://127.0.0.1:8000/api/v1/health`.

The seeded development setup can provision the local identities `admin_demo`, `manager_demo`, `pharm_fac_a`, `pharm_fac_b` and `viewer_demo`. Their passwords are configured through the applicable `MEDSUPPLY_*` environment values; no passwords are published in this repository. The public hosted demo uses the role cards on the sign-in page instead.

> Keep the backend process running while using the frontend. Do not commit local `.env` files, generated secrets or local database files.

## 3. Set up the frontend

In a second terminal:

```bash
cd MEDSUPPLY/frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. The Vite development server proxies `/api/*` to the local FastAPI service so browser requests use the frontend origin and authentication cookies work with the local setup.

## 4. Production frontend build

```bash
cd frontend
npm run build
```

This runs `tsc -b` and then `vite build`, producing static assets in `frontend/dist/`.

---

# Environment configuration

The root `.env.example` contains the minimal local configuration template. Never commit populated secrets.

| Variable | Purpose |
|---|---|
| `MEDSUPPLY_ENV` | Runtime environment such as `development` or `production`. |
| `MEDSUPPLY_DATABASE_URL` | SQLAlchemy database connection URL. The local/public demo setup uses SQLite. |
| `MEDSUPPLY_JWT_SECRET_KEY` | JWT signing secret; use a randomly generated value of at least 32 characters. |
| `MEDSUPPLY_CSRF_SECRET_KEY` | CSRF signing secret; use a separate randomly generated value of at least 32 characters. |
| `MEDSUPPLY_TRUSTED_ORIGINS` | Comma-separated trusted browser origins. Production requires explicit HTTPS origins; wildcard origins are rejected with credentialed cookies. |
| `MEDSUPPLY_BOOTSTRAP_ADMIN_USER` | Initial administrator username used by CLI/bootstrap flows. |
| `MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD` | Initial administrator password used by CLI/bootstrap flows. |
| `MEDSUPPLY_DEMO_MODE` | Enables or disables public demo provisioning and demo portals. |
| `MEDSUPPLY_DEMO_CREDENTIAL_TTL_MINUTES` | Demo credential lifetime; default is 30 minutes. |
| `MEDSUPPLY_DEMO_MAX_ACTIVE_ACCOUNTS` | Maximum active ephemeral demo accounts. |
| `MEDSUPPLY_DEMO_ACCESS_RATE_LIMIT` | Demo-access rate limit. |
| `MEDSUPPLY_DISPLAY_TIMEZONE` | Display timezone; defaults to `Asia/Kolkata`. API/storage timestamps remain UTC. |
| `MEDSUPPLY_DEMO_AS_OF_DATE` | Optional deterministic date override for the synthetic seed. |
| `MEDSUPPLY_FROZEN_UTC_NOW` | Optional fixed UTC clock value for deterministic testing. |

Generate signing secrets with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Use different values for JWT and CSRF. Do not use the sample values in `.env.example` as real secrets.

---

# Testing and verification

The repository includes backend tests, frontend unit tests, browser end-to-end tests, accessibility checks and a unified evaluation runner.

### Backend checks

```bash
cd backend
.venv/bin/ruff format --check .
.venv/bin/ruff check app tests
.venv/bin/mypy app
.venv/bin/pytest -q
```

### Frontend static checks and production build

```bash
cd frontend
npm run check:tokens
npm run format:check
npm run lint
npm run build
```

### Frontend unit tests

```bash
cd frontend
CI=1 npm test
```

### Browser end-to-end and accessibility tests

```bash
cd frontend
CI=1 npx playwright test
```

### Unified evaluation

From the repository root:

```bash
make evaluate
```

A faster evaluation path that omits the full Chromium end-to-end step is available:

```bash
make evaluate-fast
```

The Makefile also exposes `make backend-test`, `make frontend-test` and `make e2e`.

These commands describe the verification suite available in the repository. Test counts and coverage can change with later commits; consult the current test output rather than relying on a fixed number in this README.

---

# Deployment

## Current public demo topology

| Component | Hosting | Public URL |
|---|---|---|
| React frontend | Vercel | [medsupply-agnidipta-sarkar.vercel.app](https://medsupply-agnidipta-sarkar.vercel.app/) |
| FastAPI backend | Render | [medsupply-api-agnidipta-2026.onrender.com](https://medsupply-api-agnidipta-2026.onrender.com) |
| API through same-origin frontend proxy | Vercel rewrite to Render | `/api/v1/*` |

The root-level `vercel.json` configures the repository-root deployment:

- Install command: `cd frontend && npm ci --include=dev`
- Build command: `cd frontend && npm run build`
- Output directory: `frontend/dist`
- `/api/:path*` is forwarded to the Render API service.
- Remaining application paths are rewritten to the SPA entry point.

The Render service runs from the `backend` directory, installs the locked Python dependencies and starts the FastAPI application factory with Uvicorn. Its public readiness endpoint is `/api/v1/health`.

## Production configuration checklist

1. Set `MEDSUPPLY_ENV=production`.
2. Use separate randomly generated JWT and CSRF secrets, each at least 32 characters.
3. Set `MEDSUPPLY_TRUSTED_ORIGINS` to the exact HTTPS frontend origin. Do not use `*` with credentialed cookies.
4. Configure secure production cookies and HSTS behind HTTPS.
5. Set `MEDSUPPLY_DATABASE_URL` to the intended persistent database service for any deployment that must retain data.
6. Decide deliberately whether public demo mode should be enabled.
7. Bootstrap the initial production administrator using the CLI rather than a public signup route.
8. Verify `GET /api/v1/health`, login/session behavior, CSRF-protected mutations, role boundaries and report exports after deployment.

See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for the deployment-specific checklist.

---

# Known limitations

- **Synthetic data:** The public challenge demo is not connected to real hospitals, pharmacies, suppliers, live orders or actual medicine stock.
- **PDF export:** The current public deployment health response reports `UNAVAILABLE_NO_DEPENDENCY` for PDF rendering. JSON and formula-safe CSV export are separate supported paths. Do not assume PDF generation is available in this deployment.
- **Demo persistence:** The current public demo uses SQLite on a free Render web service. The service filesystem is not a durable production data store; demo state may be reset or lost across service restarts or redeployments. The synthetic seed is used to reinitialize the demo scenario.
- **Service availability:** A free hosted API service may sleep after inactivity and take time to respond to the first request after idle.
- **No autonomous execution:** Recommendations and simulations do not dispatch real stock, place real supplier orders or replace professional review.
- **Not a clinical decision system:** MedSupply supports supply-chain planning. It does not diagnose patients, prescribe medicine or provide treatment advice.

For a persistent production deployment, use a managed durable database and define backup, migration, monitoring, access-review and incident-response procedures before onboarding real operational data.

---

# Repository layout

```text
MEDSUPPLY/
├── backend/
│   ├── app/
│   │   ├── api/v1/                 # Versioned FastAPI routes
│   │   ├── cli/                    # Seed and bootstrap commands
│   │   ├── core/                   # Configuration, security and shared runtime
│   │   ├── engine/
│   │   │   ├── forecasting/        # Module 01
│   │   │   ├── expiry/              # Module 02
│   │   │   ├── redistribution/      # Module 03
│   │   │   ├── procurement/         # Module 04
│   │   │   ├── decision_intelligence/ # Module 05
│   │   │   ├── digital_twin/        # Module 07
│   │   │   ├── network_intelligence/ # Module 08
│   │   │   └── reporting/           # Module 09
│   │   └── services/               # Application and workflow services
│   ├── tests/                      # Backend test suite
│   ├── pyproject.toml
│   └── uv.lock
├── frontend/
│   ├── public/assets/brand/         # Brand SVGs and app assets
│   ├── scripts/                     # Design-token verification scripts
│   ├── src/
│   │   ├── accessibility/           # Contrast and palette checks
│   │   ├── api/                     # Typed API client and endpoint wrappers
│   │   ├── components/              # App shell, UI primitives and charts
│   │   ├── context/                 # Auth and theme contexts
│   │   ├── styles/                  # Dawn/Dusk tokens and global styles
│   │   ├── utils/                   # Shared utilities, including date handling
│   │   └── test/                    # Vitest and Testing Library tests
│   ├── e2e/                         # Playwright end-to-end tests
│   ├── package.json
│   └── package-lock.json
├── docs/
│   ├── API_INTEGRATION.md
│   ├── FRONTEND_ARCHITECTURE.md
│   ├── ACCESSIBILITY_STATEMENT.md
│   ├── DEPLOYMENT.md
│   ├── design-system-spec.md
│   └── design-decisions.md
├── tools/evaluation/                # Unified evaluation runner and rubric tooling
├── .env.example
├── Makefile
├── LICENSE
├── THIRD_PARTY_NOTICES.md
└── README.md
```

---

# Project documentation

More detailed implementation notes are maintained alongside the source:

- [API integration contract](docs/API_INTEGRATION.md)
- [Frontend architecture](docs/FRONTEND_ARCHITECTURE.md)
- [Design system specification](docs/design-system-spec.md)
- [Design decisions](docs/design-decisions.md)
- [Accessibility statement](docs/ACCESSIBILITY_STATEMENT.md)
- [Deployment guide](docs/DEPLOYMENT.md)
- [Brand identity construction sheet](docs/brand/medsupply-logo-construction.svg)
- [Third-party notices](THIRD_PARTY_NOTICES.md)

---

# License and third-party notices

The original MedSupply application source code, project documentation and project-created SVG artwork are licensed under the [MIT License](LICENSE), Copyright © 2026 Agnidipta Sarkar.

The MIT license permits use, modification, distribution, private use and commercial use of the original project, subject to preservation of the copyright and permission notice. The software is provided “AS IS”, without warranty or liability.

The MIT license does not grant trademark rights to the MedSupply name or brand marks. Third-party packages and bundled fonts retain their own licenses. See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md), including the notices for Fraunces and Instrument Sans under the SIL Open Font License 1.1.

---

<p align="center">
  Built by <a href="https://github.com/agnidiptasarkar123-dev">Agnidipta Sarkar</a>
</p>
