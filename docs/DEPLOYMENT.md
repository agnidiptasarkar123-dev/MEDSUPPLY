# MedSupply Deployment Guide

## Production Environment Checklist
`backend/app/core/config.py` enforces strict startup validation when `MEDSUPPLY_ENV=production`:
1. **`MEDSUPPLY_JWT_SECRET_KEY`** and **`MEDSUPPLY_CSRF_SECRET_KEY`** must each be at least 32 characters without weak placeholder words.
2. **`MEDSUPPLY_TRUSTED_ORIGINS`** must explicitly list HTTPS origins (`*` wildcard is rejected when credentialed cookies are enabled).
3. **`cookie_secure`** and **`hsts_enabled`** remain enforced automatically in `production` mode (serve behind HTTPS reverse proxy such as Nginx, Caddy, or a cloud load balancer forwarding the API and static SPA under the same site/origin).
4. Optional Public Demo & Timezone Controls:
   - `MEDSUPPLY_DEMO_MODE=true|false` — Enables/disables ephemeral 30-minute `DEMO_REVIEWER` provisioning via `POST /api/v1/auth/demo-access`.
   - `MEDSUPPLY_DEMO_CREDENTIAL_TTL_MINUTES` (default `30`), `MEDSUPPLY_DEMO_MAX_ACTIVE_ACCOUNTS` (default `25`), `MEDSUPPLY_DEMO_ACCESS_RATE_LIMIT` (default `10`).
   - `MEDSUPPLY_DISPLAY_TIMEZONE` (default `Asia/Kolkata`) — Controls display timezone metadata alongside strict UTC API storage.
   - `MEDSUPPLY_DEMO_AS_OF_DATE` / `MEDSUPPLY_FROZEN_UTC_NOW` — Optional deterministic pinning for regression tests.
5. Run database migrations + bootstrap an initial administrator via CLI:
   ```bash
   python -m app.cli.bootstrap
   ```

## Backend Runtime
Build/run FastAPI via Uvicorn/Gunicorn workers serving `/api/v1`:
```bash
uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --workers 2
```
Health readiness probe: `GET /api/v1/health` returns `database_ready`, `regional_state_seeded`, and `pdf_capability`.

## Frontend Static Build
```bash
cd frontend
npm ci
npm run build
```
Serve `frontend/dist/` as static assets behind your reverse proxy, routing `/api/v1/*` upstream to the FastAPI backend so `HttpOnly` auth cookies (`path=/api/v1`) and double-submit CSRF tokens work seamlessly over HTTPS.
