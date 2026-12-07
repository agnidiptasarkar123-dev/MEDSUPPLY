# MedSupply API Integration Contract (`/api/v1`)

## Overview
All platform operational views and actions communicate over versioned JSON endpoints under `/api/v1` hosted by FastAPI (`backend/app/main.py` and `backend/app/api/v1/router.py`). Authentication relies strictly on **HttpOnly cookie JWTs** (`medsupply_access_token`), server-persisted sessions (`UserSession`), signed double-submit CSRF tokens (`X-CSRF-Token`), strict `Origin`/`Referer` validation, Argon2id password verification, and server-side RBAC + facility boundaries.

## Uniform Response Envelope (`app/schemas/common.py`)
Every endpoint returns a consistent envelope:

```json
{
  "success": true,
  "data": {},
  "request_id": "REQ-...",
  "meta": {
    "request_id": "REQ-...",
    "pagination": { "total": 14, "page": 1, "page_size": 5, "total_pages": 3 }
  }
}
```

Error responses omit stack traces and secrets:

```json
{
  "success": false,
  "error": { "code": "FORBIDDEN", "message": "...", "details": {} },
  "request_id": "REQ-...",
  "meta": { "request_id": "REQ-..." }
}
```

## Endpoint Catalog
- `GET /api/v1/health` — Public database readiness, regional seed status, and honest PDF library capability (`PdfCapabilityStatus`).
- `POST /api/v1/auth/login` (`remember_me`), `GET /api/v1/auth/me`, `GET /api/v1/auth/csrf`, `POST /api/v1/auth/logout`, `POST /api/v1/auth/change-password`.
- `GET /api/v1/auth/demo-config`, `POST /api/v1/auth/demo-access` — Public demo availability status and ephemeral 30-minute `DEMO_REVIEWER` provisioning (`Cache-Control: no-store`, quota & rate-limited when `MEDSUPPLY_DEMO_MODE=true`; `403` when disabled).
- `GET /api/v1/dashboard/summary` — Cross-module executive summary across Modules 01–08 with UTC timestamps (`server_time_utc`, `snapshot_generated_at_utc`) and `display_timezone` (`Asia/Kolkata`).
- `GET /api/v1/dashboard/timeseries` — Conserved daily (`7D`, `1M`, `CUSTOM`) or monthly aggregated (`6M`, `1Y`) historical demand, stock trajectory, receipts, and Module 01 forecast confidence bounds plus `monthly_strip`.
- `GET /api/v1/inventory`, `GET /api/v1/inventory/batches` — Paginated batch-level FEFO & reservation breakdown.
- `GET /api/v1/forecasts`, `GET /api/v1/forecasts/{facility_id}/{medicine_id}` — Module 01 SES + weekday seasonality forecasts and prediction intervals.
- `GET /api/v1/expiry` — Module 02 FEFO projections, wastage sensitivity bounds, and batch alerts.
- `GET /api/v1/redistribution/proposals`, `POST /api/v1/redistribution/proposals/{proposal_id}/workflows` — Module 03 donor-protected transfer proposals & queuing.
- `GET/POST /api/v1/redistribution/workflows/{...}` — Module 06 optimistic concurrency, live Module 03 revalidation, `approve`, `reject`, `dispatch`, `complete`.
- `GET /api/v1/procurement/suggestions`, `POST /api/v1/procurement/suggestions/{suggestion_id}/workflows` — Module 04 Scenario A/B/C procurement recommendations.
- `GET/POST /api/v1/procurement/workflows/{...}` — Module 06 live Module 04 Scenario B revalidation, `approve`, `reject`, `mark-ordered`, `mark-received`.
- `GET /api/v1/explanations/{entity_type}/{entity_id}` — Module 05 deterministic evidence bundles (`STOCKOUT`, `EXPIRY`, `REDISTRIBUTION`, `PROCUREMENT`, `NETWORK`).
- `GET /api/v1/simulations/baseline`, `GET /api/v1/simulations/runs`, `POST /api/v1/simulations/run`, `POST /api/v1/simulations/compare` — Module 07 isolated read-only Digital Twin simulations.
- `GET /api/v1/network/overview` — Module 08 graph topology (`nodes`, `edges`) and ranked bottleneck findings.
- `GET /api/v1/reports`, `POST /api/v1/reports/generate`, `GET /api/v1/reports/compare`, `GET /api/v1/reports/{id}`, `GET /api/v1/reports/{id}/export/{json|csv|pdf}` — Module 09 unified reports and sanitized exports.
- `GET/PATCH /api/v1/settings`, `GET/POST/PATCH /api/v1/users`, `GET /api/v1/audit-log`, `GET /api/v1/audit-log/verify`, `POST /api/v1/simulator/reset`.

## Security & Facility Scoping
- `VIEWER`: Strictly read-only regional overview.
- `DEMO_REVIEWER`: Time-bounded ephemeral reviewer for public demos; strictly read-only inspection plus isolated `SIMULATIONS_RUN` dry runs (cannot approve/reject workflows, manage users, mutate settings, or reset simulator baselines).
- `PHARMACIST`: Restricted to `assigned_facility_id`; cross-facility queries return HTTP `403`.
- `SUPPLY_MANAGER`: Reviews and transitions transfer & procurement workflows; denied Admin settings/audit routes (`403`).
- `ADMIN`: Manages users, engine settings, audit verification, and simulator resets; separation of duties prevents approving clinical transfers/procurement (`403`).
