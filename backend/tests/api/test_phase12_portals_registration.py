
from app.core.security.permissions import UserRole
from app.db.migrations.runner import run_migrations
from app.main import create_app
from app.models.registration import RegistrationStatus
from app.services.demo_seed_service import ensure_regional_state_seeded
from fastapi.testclient import TestClient

from tests.module06_helpers import (
    STRONG_PASS,
    login_client,
    make_temp_sqlite_db,
    make_test_settings,
)


def _csrf_headers(csrf: str) -> dict[str, str]:
    return {"Origin": "http://testserver", "X-CSRF-Token": csrf}


def _make_seeded_client(
    *,
    demo_mode: bool = True,
    max_active: int = 30,
    rate_limit: int = 100,
) -> tuple[TestClient, object, object]:
    _, eng, factory = make_temp_sqlite_db()
    run_migrations(eng)
    with factory() as s:
        ensure_regional_state_seeded(s)
    settings = make_test_settings(str(eng.url)).model_copy(
        update={
            "demo_mode": demo_mode,
            "demo_max_active_accounts": max_active,
            "demo_access_rate_limit": rate_limit,
        }
    )
    app = create_app(settings=settings, engine=eng)
    return TestClient(app, base_url="http://testserver"), factory, app


def test_unified_demo_portals_isolation_regeneration_and_permissions() -> None:
    """Phase 1, 2 & 8: Role portals enforce RBAC, regeneration, and sandbox barriers."""
    client_admin, factory, app = _make_seeded_client()
    client_other = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]

    # Public config exposes all 4 demo portals cleanly without leaking admin/staff creds
    cfg = client_admin.get("/api/v1/auth/demo-config")
    assert cfg.status_code == 200
    portals = cfg.json()["data"]["portals"]
    assert {p["role"] for p in portals} == {
        UserRole.DEMO_ADMIN.value,
        UserRole.DEMO_SUPPLY_MANAGER.value,
        UserRole.DEMO_PHARMACIST.value,
        UserRole.DEMO_VIEWER.value,
    }

    # Attempting to mint real production ADMIN or SUPPLY_MANAGER role via demo-access is rejected
    for forbidden_role in ("ADMIN", "SUPPLY_MANAGER", "PHARMACIST", "VIEWER"):
        bad = client_admin.post(
            "/api/v1/auth/demo-access",
            json={"role": forbidden_role},
            headers={"Origin": "http://testserver"},
        )
        assert bad.status_code == 403

    # Generate all 4 distinct portal identities
    creds: dict[str, dict[str, str]] = {}
    for role_val in (
        UserRole.DEMO_ADMIN.value,
        UserRole.DEMO_SUPPLY_MANAGER.value,
        UserRole.DEMO_PHARMACIST.value,
        UserRole.DEMO_VIEWER.value,
    ):
        r = client_admin.post(
            "/api/v1/auth/demo-access",
            json={"role": role_val},
            headers={"Origin": "http://testserver"},
        )
        assert r.status_code == 200, r.text
        assert r.headers.get("cache-control") == "no-store"
        creds[role_val] = r.json()["data"]

    # 1. Verify DEMO_VIEWER is strictly read-only
    vw = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    vw_csrf = login_client(vw, creds["DEMO_VIEWER"]["username"], creds["DEMO_VIEWER"]["password"])
    assert vw.get("/api/v1/dashboard/summary").status_code == 200
    assert vw.get("/api/v1/simulations/runs").status_code == 200
    assert (
        vw.post(
            "/api/v1/simulations/run",
            json={"scenario_id": "S-BAD", "horizon_days": 7, "events": []},
            headers=_csrf_headers(vw_csrf),
        ).status_code
        == 403
    )
    assert vw.get("/api/v1/registrations").status_code == 403
    assert vw.get("/api/v1/users").status_code == 403

    # 2. Verify DEMO_PHARMACIST is strictly facility-scoped to FAC-B
    ph = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    login_client(ph, creds["DEMO_PHARMACIST"]["username"], creds["DEMO_PHARMACIST"]["password"])
    assert ph.get("/api/v1/forecasts/FAC-B/MED-X").status_code == 200
    assert ph.get("/api/v1/forecasts/FAC-A/MED-X").status_code == 403
    assert ph.get("/api/v1/users").status_code == 403

    # 3. Verify DEMO_SUPPLY_MANAGER cannot access admin user directory or audit ledger
    sm = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    login_client(
        sm,
        creds["DEMO_SUPPLY_MANAGER"]["username"],
        creds["DEMO_SUPPLY_MANAGER"]["password"],
    )
    assert sm.get("/api/v1/redistribution/proposals").status_code == 200
    assert sm.get("/api/v1/users").status_code == 403
    assert sm.get("/api/v1/registrations").status_code == 403
    assert sm.get("/api/v1/audit-log").status_code == 403

    # 4. DEMO_ADMIN works inside its sandbox; blocks real settings and cross-sandbox access
    da1 = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    da1_csrf = login_client(
        da1, creds["DEMO_ADMIN"]["username"], creds["DEMO_ADMIN"]["password"]
    )
    assert da1.get("/api/v1/audit-log").status_code == 200
    assert da1.get("/api/v1/audit-log/verify").status_code == 200
    assert da1.get("/api/v1/permissions/matrix").status_code == 200
    regs1 = da1.get("/api/v1/registrations").json()["data"]["items"]
    assert len(regs1) == 2
    assert all(r["sandbox_id"] == creds["DEMO_ADMIN"]["sandbox_id"] for r in regs1)

    # Global production settings patch forbidden even for DEMO_ADMIN
    cur_cfg = da1.get("/api/v1/settings").json()["data"]
    assert (
        da1.patch(
            "/api/v1/settings",
            json={
                "settings": cur_cfg["settings"],
                "reason": "Demo admin attempting production settings edit",
                "expected_version": cur_cfg["version"],
            },
            headers=_csrf_headers(da1_csrf),
        ).status_code
        == 403
    )

    # Second visitor generates a SECOND DEMO_ADMIN portal -> strict cross-sandbox isolation
    r_da2 = client_other.post(
        "/api/v1/auth/demo-access",
        json={"role": UserRole.DEMO_ADMIN.value},
        headers={"Origin": "http://testserver"},
    )
    assert r_da2.status_code == 200
    da2_creds = r_da2.json()["data"]
    assert da2_creds["sandbox_id"] != creds["DEMO_ADMIN"]["sandbox_id"]

    da2 = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    da2_csrf = login_client(da2, da2_creds["username"], da2_creds["password"])
    target_from_sbx1 = regs1[0]
    cross_sbx = da2.post(
        f"/api/v1/registrations/{target_from_sbx1['id']}/approve",
        json={
            "confirm_authorized": True,
            "assigned_role": "VIEWER",
            "assigned_facility_id": None,
            "reason": "Cross sandbox attempt",
            "expected_version": target_from_sbx1["version"],
        },
        headers={**_csrf_headers(da2_csrf), "Idempotency-Key": "cross-sbx-1"},
    )
    assert cross_sbx.status_code == 403

    # Tampered regeneration token rejected cleanly without revoking existing demo user
    tampered = client_admin.post(
        "/api/v1/auth/demo-access",
        json={
            "role": UserRole.DEMO_ADMIN.value,
            "regeneration_token": creds["DEMO_ADMIN"]["regeneration_token"] + "tamper",
        },
        headers={"Origin": "http://testserver"},
    )
    assert tampered.status_code == 403
    assert da1.get("/api/v1/audit-log").status_code == 200

    # Valid regeneration revokes ONLY DEMO_ADMIN old identity & sessions, leaving Viewer unaffected
    regen = client_admin.post(
        "/api/v1/auth/demo-access",
        json={
            "role": UserRole.DEMO_ADMIN.value,
            "regeneration_token": creds["DEMO_ADMIN"]["regeneration_token"],
        },
        headers={"Origin": "http://testserver"},
    )
    assert regen.status_code == 200
    new_admin_creds = regen.json()["data"]
    assert new_admin_creds["username"] != creds["DEMO_ADMIN"]["username"]

    # Old DEMO_ADMIN active session & login fail immediately; DEMO_VIEWER stays unaffected
    assert da1.get("/api/v1/audit-log").status_code == 401
    assert vw.get("/api/v1/dashboard/summary").status_code == 200

    # New DEMO_ADMIN can reset its own isolated sandbox cleanly
    da_new = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    da_new_csrf = login_client(
        da_new, new_admin_creds["username"], new_admin_creds["password"]
    )
    rst = da_new.post(
        "/api/v1/simulator/reset",
        json={"reason": "Reset sandbox workspace", "reseed_demo": True},
        headers=_csrf_headers(da_new_csrf),
    )
    assert rst.status_code == 200
    assert len(da_new.get("/api/v1/registrations").json()["data"]["items"]) == 2


def test_public_signup_admin_approval_lifecycle_and_concurrency() -> None:
    """Phase 3, 4 & 8: Pending applicants get 0 privileges until real ADMIN approves."""
    client, factory, app = _make_seeded_client()

    # Bootstrap real ADMIN directly via user_service (first-admin never created by public signup)
    from app.core.security.passwords import PasswordService
    from app.services.auth_service import normalize_username  # noqa: F401
    from app.services.user_service import bootstrap_initial_admin

    with factory() as s:  # type: ignore[call-non-callable]
        bootstrap_initial_admin(
            s,
            username="real_admin",
            password=STRONG_PASS,
            password_service=PasswordService(time_cost=1, memory_cost_kib=1024, parallelism=1),
            request_id="REQ-BOOT-1",
        )

    # 1. Applicant registers requesting ADMIN role -> stays PENDING_ADMIN_APPROVAL with 0 access
    r_sub = client.post(
        "/api/v1/registrations",
        json={
            "full_name": "Priya Sen",
            "work_email": "priya.sen@regional.health",
            "password": STRONG_PASS,
            "job_title": "Clinical Coordinator",
            "organization": "Metro Hospital",
            "requested_role": "ADMIN",
            "requested_facility_id": None,
            "explanation": "Evaluating regional medicine coverage.",
        },
        headers={"Origin": "http://testserver"},
    )
    assert r_sub.status_code == 200, r_sub.text
    receipt = r_sub.json()["data"]
    reg_id = receipt["registration"]["id"]
    lookup_secret = receipt["lookup_secret"]
    assert receipt["registration"]["status"] == RegistrationStatus.PENDING_ADMIN_APPROVAL.value

    # Applicant CANNOT login while pending, CANNOT self-approve unauthenticated
    r_early_login = client.post(
        "/api/v1/auth/login",
        json={"username": "priya.sen@regional.health", "password": STRONG_PASS},
        headers={"Origin": "http://testserver"},
    )
    assert r_early_login.status_code == 401
    assert (
        client.post(
            f"/api/v1/registrations/{reg_id}/approve",
            json={
                "confirm_authorized": True,
                "assigned_role": "ADMIN",
                "assigned_facility_id": None,
                "reason": "Self approve attempt",
                "expected_version": 1,
            },
            headers={"Origin": "http://testserver", "Idempotency-Key": "unauth-app-1"},
        ).status_code
        == 401
    )

    # 2. DEMO_ADMIN cannot approve a REAL onboarding request (strict sandbox separation!)
    r_demo_adm = client.post(
        "/api/v1/auth/demo-access",
        json={"role": UserRole.DEMO_ADMIN.value},
        headers={"Origin": "http://testserver"},
    ).json()["data"]
    da = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    da_csrf = login_client(da, r_demo_adm["username"], r_demo_adm["password"])
    assert (
        da.post(
            f"/api/v1/registrations/{reg_id}/approve",
            json={
                "confirm_authorized": True,
                "assigned_role": "VIEWER",
                "assigned_facility_id": None,
                "reason": "Demo admin touching real onboarding",
                "expected_version": 1,
            },
            headers={**_csrf_headers(da_csrf), "Idempotency-Key": "sbx-real-1"},
        ).status_code
        == 403
    )

    # 3. ADMIN requests info -> keeps PENDING -> applicant replies -> Admin approves FAC-B
    adm = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    adm_csrf = login_client(adm, "real_admin", STRONG_PASS)
    r_info = adm.post(
        f"/api/v1/registrations/{reg_id}/request-info",
        json={"prompt": "Confirm facility code before activation.", "expected_version": 1},
        headers=_csrf_headers(adm_csrf),
    )
    assert r_info.status_code == 200
    assert r_info.json()["data"]["status"] == RegistrationStatus.PENDING_ADMIN_APPROVAL.value

    r_reply = client.post(
        f"/api/v1/registrations/{reg_id}/applicant-action",
        json={
            "lookup_secret": lookup_secret,
            "action": "RESPOND_INFO",
            "followup_note": "Assigned to North Valley FAC-B cold chain team.",
        },
        headers={"Origin": "http://testserver"},
    )
    assert r_reply.status_code == 200
    cur_ver = r_reply.json()["data"]["version"]

    # Downgrade ADMIN request safely to scoped PHARMACIST (FAC-B) upon explicit confirmation
    r_app = adm.post(
        f"/api/v1/registrations/{reg_id}/approve",
        json={
            "confirm_authorized": True,
            "assigned_role": "PHARMACIST",
            "assigned_facility_id": "FAC-B",
            "reason": "Verified clinical credential; approved scoped to FAC-B only.",
            "expected_version": cur_ver,
        },
        headers={**_csrf_headers(adm_csrf), "Idempotency-Key": "adm-app-reg-1"},
    )
    assert r_app.status_code == 200, r_app.text
    assert r_app.json()["data"]["status"] == RegistrationStatus.APPROVED.value
    assert r_app.json()["data"]["approved_role"] == "PHARMACIST"

    # Simultaneous reject race with stale version is blocked atomically (409)
    r_stale_rej = adm.post(
        f"/api/v1/registrations/{reg_id}/reject",
        json={"reason": "Simultaneous reject race", "expected_version": cur_ver},
        headers={**_csrf_headers(adm_csrf), "Idempotency-Key": "adm-rej-race-1"},
    )
    assert r_stale_rej.status_code == 409

    # Activated applicant logs in cleanly with strictly FAC-B PHARMACIST permissions
    priya = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    login_client(priya, "priya.sen@regional.health", STRONG_PASS)
    assert priya.get("/api/v1/forecasts/FAC-B/MED-X").status_code == 200
    assert priya.get("/api/v1/forecasts/FAC-A/MED-X").status_code == 403
    assert priya.get("/api/v1/users").status_code == 403

    # 4. Separate applicant registered -> REJECTED -> login permanently denied & audit verified
    r_sub2 = client.post(
        "/api/v1/registrations",
        json={
            "full_name": "Unauthorized External",
            "work_email": "ext@unverified.example",
            "password": STRONG_PASS,
            "job_title": "Contractor",
            "organization": "External",
            "requested_role": "SUPPLY_MANAGER",
        },
        headers={"Origin": "http://testserver"},
    ).json()["data"]
    r_rej = adm.post(
        f"/api/v1/registrations/{r_sub2['registration']['id']}/reject",
        json={"reason": "Unable to verify institutional affiliation.", "expected_version": 1},
        headers={**_csrf_headers(adm_csrf), "Idempotency-Key": "adm-rej-ext-1"},
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["data"]["status"] == RegistrationStatus.REJECTED.value
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "ext@unverified.example", "password": STRONG_PASS},
            headers={"Origin": "http://testserver"},
        ).status_code
        == 401
    )

    # Tamper-evident hash chain must verify cleanly across all registration + activation events
    assert adm.get("/api/v1/audit-log/verify").json()["data"]["verified"] is True
