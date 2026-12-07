# Security Red Team Matrix (Judge D)

| Attack Vector | Target Endpoint / Component | Verification Test |
|---|---|---|
| Viewer escalation to Admin / Mutations | `/api/v1/users`, `/api/v1/settings`, `/api/v1/simulator/reset` | `test_phase12_portals_registration.py` + `test_api_rbac_security.py` |
| Pharmacist cross-facility access | `/api/v1/forecasts/FAC-A/MED-X` as `DEMO_PHARMACIST` (`FAC-B`) | `test_unified_demo_portals_isolation_regeneration_and_permissions` |
| Public self-signup bypassing approval | `POST /api/v1/auth/login` while `PENDING_ADMIN_APPROVAL` | `test_public_signup_admin_approval_lifecycle_and_concurrency` |
| Self-approval / unauthenticated approval | `POST /api/v1/registrations/{id}/approve` | `test_public_signup_admin_approval_lifecycle_and_concurrency` |
| Minting real roles via demo portal endpoint | `POST /api/v1/auth/demo-access {"role":"ADMIN"}` | Returns `403 INVALID_DEMO_ROLE` |
| Reuse of expired or regenerated demo credentials | `POST /api/v1/auth/demo-access` with `regeneration_token` | Old session returns `401`; other roles unaffected |
| Cross-sandbox admin tampering | `DEMO_ADMIN` #2 targeting `DEMO_ADMIN` #1 `sandbox_id` | Returns `403 SANDBOX_ISOLATION_VIOLATION` |
| Tampered regeneration token DoS | Invalid HMAC suffix on `regeneration_token` | Returns `403 INVALID_REGENERATION_TOKEN`; target stays active |
| Concurrent approve vs reject race | Identical stale `expected_version` on registration | Atomic lock returns `409 REGISTRATION_VERSION_CONFLICT` |
| Missing CSRF / untrusted Origin on mutation | Write APIs without `Origin` / `X-CSRF-Token` | Verified in `tests/security/` |
| Browser JWT token leakage | `window.localStorage` after sign-in | `platform.spec.ts` asserts `null` |
