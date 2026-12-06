# MedSupply Deployment Guide

## Production Environment Checklist
`backend/app/core/config.py` enforces strict startup validation when `MEDSUPPLY_ENV=production`:
1. **`MEDSUPPLY_JWT_SECRET_KEY`** and **`MEDSUPPLY_CSRF_SECRET_KEY`** must each be at least 32 characters without weak placeholder words.
2. **`MEDSUPPLY_TRUSTED_ORIGINS`** must explicitly list HTTPS origins (`*` wildcard is rejected when credentialed cookies are enabled).
3. **`cookie_secure`** and **`hsts_enabled`** remain enforced automatically in `production` mode (serve behind HTTPS reverse proxy such as Nginx, Caddy, or a cloud load balancer forwarding the API and static SPA under the same site/origin).
4. Run database migrations + bootstrap an initial administrator via CLI:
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
