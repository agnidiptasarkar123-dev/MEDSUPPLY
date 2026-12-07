# Provisional 100-Point Scoring Rubric & Release Gates

> [!NOTE]
> Provisional internal rubric (no official external hackathon rubric file present in repository). README claims are never accepted as proof; every score cites observed files and executed test exit codes.

## Dimension Weights (100 Points Total)

| Dimension | Max Weight | Evaluation Scope |
|---|---:|---|
| Problem statement alignment | 20 | Core regional healthcare supply crisis fit & workflow utility |
| Algorithmic & domain correctness | 15 | Modules 01–09 mathematical determinism, FEFO, conservation, HHI |
| End-to-end functionality | 15 | Full-stack FastAPI + React + registration & portal journeys |
| Security & role governance | 15 | RBAC, sandbox boundaries, Argon2id, CSRF, audit chain, cloud readiness |
| Explainability & data integrity | 10 | 11-section trace provenance, UTC/IST clarity, `SIMULATED DATA` labels |
| Accessibility | 10 | WCAG 2.2 AA contrast, keyboard navigation, axe-core, responsive 320px |
| Code quality & testing | 10 | Strict typing, zero unjustified suppressions, real test assertions |
| UX & demo readiness | 5 | Split-glass login, unified 4-portal cards, first-time reviewer journey |
| **Total** | **100** | Audited empirically by `tools/evaluation/run_judge.py` |

## Evidence Status Taxonomy
- **`VERIFIED`**: Proven by executed test/check exit code `0` in this run.
- **`PARTIALLY VERIFIED`**: Core behavior verified locally; environment-dependent behaviors remain unverified.
- **`UNVERIFIED`**: Could not be executed against the target environment (e.g. external cloud reverse proxy / TLS termination).
- **`FAILED`**: Test, build, security check, or invariant violated.

## Mandatory `NO-GO` Fail Gates (10 Rules)
1. Public demo credential grants access to real production administration (`ADMIN` production accounts/settings).
2. Pending registered user obtains requested role without Administrator approval.
3. User can escalate their own role or approve own registration via API request.
4. Demo user in one sandbox accesses or modifies another visitor's sandbox.
5. Critical credentials, JWTs in web storage, or plaintext passwords leak in bundles/logs/tests.
6. Core inventory, conservation, or redistribution math fails tests.
7. Main hosted demo cannot be entered cleanly by an independent evaluator.
8. Workflow silently reports success when backend rejects the operation.
9. Simulated data is presented as live real-world stock without simulation labelling.
10. Required backend tests, security tests, frontend unit/E2E tests, lint, strict type checks, or production build fail.
