# Remote First-Time Evaluator Walkthrough (Judge G)

Assumes an external evaluator with **zero prior credentials** visiting the application login screen in a clean browser context:

1. **Discovery**: Lands on unified single sign-in screen (`/`) presenting normal coordinator sign-in alongside **Request an account** and the **Explore MedSupply Demo** 4-role card grid.
2. **Administrator / Auditor Portal**: Clicks `Generate demo credentials` on *Administrator / Auditor*, inspects `demo_adm_*`, optional show/copy/regenerate, clicks `Enter this portal` -> opens `/approvals-audit` with sandboxed **User Access Requests** queue, **Authoritative Role-Permission Matrix**, and SHA-256 audit verification.
3. **Supply Manager Portal**: Logs out -> generates `demo_mgr_*` -> inspects Overview bento time-series charts (`7D`/`1M`/`6M`/`1Y`/`Custom`), `SIMULATED LIVE` playback, redistribution/procurement workflows, Digital Twin Lab, and Network Health topology.
4. **Pharmacist Portal**: Logs out -> generates `demo_phm_*` -> enters `/inventory` strictly scoped to Facility `FAC-B` with near-expiry FEFO batches (`B-BX-NEAR`) while `FAC-A` stays server-restricted (`403`).
5. **Viewer / Evaluator Portal**: Logs out -> generates `demo_vw_*` -> confirms read-only visibility across dashboards and reports with mutation actions blocked (`403`).
6. **Public Registration**: Opens `Request an account`, submits applicant details with requested role, confirms helper warning `"Your requested role is subject to administrator approval"`, receives `PENDING_ADMIN_APPROVAL` + lookup secret (zero session or role escalation).
