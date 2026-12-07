# MedSupply Security Architecture (Module 06)

## 1. Security Model & Principles

Module 06 implements an application-level authentication, authorization, CSRF protection, rate limiting, and secret management layer for MedSupply (`Explainable Medicine Supply Intelligence Platform`). Every operational data path operates on **simulated operational data only**; no real patients, prescriptions, or external logistics integrations are executed.

Core design principles:
1. **Explicit Environment Configuration**: Secrets are loaded via `SecuritySettings.from_env()` (`backend/app/core/config.py`) with zero fallback secrets. Signing keys shorter than `32` characters (`MIN_SIGNING_SECRET_CHARS`) or matching weak placeholder markers (`WEAK_SECRET_MARKERS`) fail validation immediately via `SecurityConfigError`.
2. **Production Defaults**: `SecuritySettings` defaults to `environment="production"`, `cookie_secure=True`, `hsts_enabled=True`, and strict `trusted_origins` rejecting wildcard `*` origins when `allow_credentials=True`.
3. **Fail-Closed Authorization**: Unauthenticated requests return generic `401 Unauthorized` without revealing account existence; missing RBAC permissions or facility scope violations return `403 Forbidden` and emit a `SECURITY_POLICY_REJECTION` audit event.

---

## 2. Password Hashing & Credential Lifecycle

- Implemented in `PasswordService` (`backend/app/core/security/passwords.py`) backed by `argon2-cffi` (**Argon2id**, never SHA/bcrypt/plain salted hashes).
- Default Argon2id parameters: `time_cost=3`, `memory_cost_kib=65536` (`64 MiB`), `parallelism=2`.
- Password policy enforces length bounds (`min_password_length=12`, `max_password_length=1024`) to prevent weak passphrases and CPU-exhaustion DoS payloads.
- Constant-time unknown-user dummy verification (`verify_dummy_timing`) mitigates user enumeration on `/api/v1/auth/login`.
- Rehash-on-login (`needs_rehash`) transparently upgrades hashes whenever Argon2id work factors increase.
- Password rotation (`POST /api/v1/auth/change-password` -> `change_user_password` in `backend/app/services/auth_service.py`): verifies the current password, updates `password_hash` and `password_changed_at`, increments `User.token_version`, revokes all active `UserSession` rows, clears cookies, and records `AuditAction.PASSWORD_CHANGED`.

---

## 3. Session Tracking, JWT Policy & Cookie Transport

- Implemented in `JWTService` (`backend/app/core/security/jwt.py`) and `auth_service.py`:
  - **Algorithm Pinning**: Accepts only server-configured HMAC algorithms (`HS256`, `HS384`, `HS512`), rejecting `alg=none`, asymmetric confusion (`RS256`), and mismatched header algorithms.
  - **Short-Lived Tokens**: `access_token_ttl_minutes=15` with `iss` (`medsupply-api`), `aud` (`medsupply-clients`), `sub`, `jti`, `iat`, `exp`, `token_type="access"`, and `token_version` required. Future `iat` beyond `clock_skew_seconds` is rejected.
  - **HttpOnly Cookies**: Issued in `POST /api/v1/auth/login` with `HttpOnly=True`, `SameSite=lax` (configurable to `strict`), `Secure=True` in production, and scoped to `/api/v1`.
  - **Stateful Revocation (`UserSession`)**: Every request validates both the cryptographic JWT and the persisted `UserSession` (`revoked_at is None`, `expires_at > now`) alongside `user.is_active` and `user.token_version == claims.token_version`.
- No default credentials ship in source code; initial administrator provisioning uses CLI `python -m app.cli.bootstrap` (`backend/app/cli/bootstrap.py`) with `MEDSUPPLY_BOOTSTRAP_ADMIN_USER` and `MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD`, permitting single-run bootstrap only (`BOOTSTRAP_ALREADY_COMPLETED` if an `ADMIN` already exists).

---

## 4. CSRF, CORS, Security Headers & Rate Limiting

- **CSRF Protection (`CSRFService`, `backend/app/core/security/csrf.py`)**:
  - State-changing endpoints enforce `require_csrf` (`backend/app/api/deps.py`):
    1. Exact `Origin` (or `Referer` origin fallback) allowlist validation against `trusted_origins`.
    2. HMAC-SHA256 double-submit verification matching cookie `medsupply_csrf_token` (`non-HttpOnly`) with `X-CSRF-Token` header bound cryptographically to `session_binding = claims.jti`.
  - `/api/v1/auth/login` and `/api/v1/auth/logout` enforce `Origin` validation via `validate_origin`.
- **Response Headers (`backend/app/main.py`)**:
  - `X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Permissions-Policy: geolocation=(), microphone=(), camera=()`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; base-uri 'none'`, `Referrer-Policy: strict-origin-when-cross-origin`, `Strict-Transport-Security` (when `hsts_enabled=True`), and `Cache-Control: no-store` on `/api/v1/auth/*`. Unexpected server faults return generic sanitized `INTERNAL_SERVER_ERROR` JSON with `request_id` (zero traceback disclosure).
- **Rate Limiting (`SlidingWindowRateLimiter`, `backend/app/core/security/rate_limiting.py`)**:
  - Sliding-window per-client/per-bucket throttling returning HTTP `429` with `Retry-After` on login attempts (`login_rate_limit=10`), write mutations (`write_rate_limit=30`), and audit verification (`audit_verify_rate_limit=10`). Forwarded headers (`X-Forwarded-For`) are ignored unless `trust_proxy_headers=True`.

---

## 5. Role-Based Access Control (RBAC) & Safety Invariants

Defined centrally in `backend/app/core/security/permissions.py`:

| Role | Key Capabilities | Restrictions |
| --- | --- | --- |
| `VIEWER` | Read dashboards, alerts, workflows, explanations | Cannot create, approve, reject, dispatch, manage users, view audit logs, or reset simulator |
| `DEMO_REVIEWER` | Ephemeral public demo role (`MEDSUPPLY_DEMO_MODE=true`); read-only operational views plus isolated Digital Twin `SIMULATIONS_RUN` dry runs | Time-bounded (`expires_at`, 30-min default), hashed via Argon2id, provisioned with `Cache-Control: no-store` under quota & IP rate limits; cannot approve/reject workflows, mutate settings, manage users, view audit logs, or reset baselines |
| `PHARMACIST` | Facility-scoped read access; propose transfers (`TRANSFER_REQUEST_CREATE`) and confirm receipt (`TRANSFER_COMPLETE`) for assigned facility | Strictly confined to `assigned_facility_id`; cannot self-approve own requests (`SELF_APPROVAL_FORBIDDEN`); cannot approve procurement or transfers |
| `SUPPLY_MANAGER` | Network-wide read access; approve/reject/dispatch transfers; approve/reject/mark ordered/received procurement | Cannot create/modify/deactivate users, view/verify global audit ledger, or reset simulator |
| `ADMIN` | User lifecycle (`USERS_*`), global audit log view & verification (`AUDIT_READ`, `AUDIT_VERIFY`), simulator reset (`SIMULATOR_RESET`), read access | Self role modification forbidden (`SELF_ROLE_MODIFICATION_FORBIDDEN`); last active `ADMIN` cannot be demoted or deactivated (`LAST_ACTIVE_ADMIN_PROTECTED`) |
