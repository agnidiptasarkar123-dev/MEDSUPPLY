# Evaluation Evidence Matrix

| Criterion | Authoritative Artifacts | Verification Source |
|---|---|---|
| Deterministic Forecasting & FEFO | `backend/app/engine/forecasting/`, `backend/app/engine/expiry/` | `pytest tests/engine/` |
| Redistribution & Procurement | `backend/app/engine/redistribution/`, `backend/app/engine/procurement/` | `pytest tests/engine/` |
| Explainability & Digital Twin | `backend/app/engine/decision_intelligence/`, `backend/app/engine/digital_twin/` | `pytest tests/engine/` |
| Network Graph & HHI Reconciliation | `backend/app/engine/network_intelligence/` | `test_phase11_refinement.py` |
| Auth, Demo Portals, Registration, RBAC | `app/core/security/permissions.py`, `app/services/{auth,user,registration}_service.py` | `test_phase11_refinement.py`, `test_phase12_portals_registration.py` |
| Audit Hash-Chain Integrity | `app/services/audit_service.py` | `tests/security/`, `tests/api/` |
| Frontend Accessibility & UI | `frontend/src/`, `frontend/src/accessibility/palette.ts` | `contrast.test.ts`, `App.test.tsx`, `platform.spec.ts` |
| Static Analysis & Repo Hygiene | `pyproject.toml`, `eslint.config.js`, `.gitignore` | `ruff`, `mypy`, `eslint`, `check-tokens.mjs`, `git` size check |
