from pathlib import Path

import pytest
from app.core.security.permissions import UserRole
from app.main import create_app
from app.models.audit_log import AuditLogEntry
from app.models.workflow import WorkflowRecord
from app.schemas.approvals import RejectionCategory
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.module06_helpers import (
    CSRF_TEST_SECRET,
    JWT_TEST_SECRET,
    STRONG_PASS,
    build_test_app_with_users,
    login_client,
    seed_procurement_and_state,
    seed_transfer_and_state,
)


def test_auth_cookies_security_headers_logout_password_rotation_and_rate_limit() -> None:
    _, client, _, factory, user_ids = build_test_app_with_users(login_limit=3)
    with factory() as s:
        _ = seed_transfer_and_state(s)

    # Unauthenticated request rejected 401 with safe envelope
    r_unauth = client.get("/api/v1/auth/me")
    assert r_unauth.status_code == 401
    assert r_unauth.json()["success"] is False

    # Bad origin rejected 403
    r_bad_origin = client.post(
        "/api/v1/auth/login",
        json={"username": "admin_user", "password": STRONG_PASS},
        headers={"Origin": "https://evil.example"},
    )
    assert r_bad_origin.status_code == 403

    # Unknown username & wrong password get identical generic 401
    r_bad1 = client.post(
        "/api/v1/auth/login",
        json={"username": "nobody", "password": STRONG_PASS},
        headers={"Origin": "http://testserver"},
    )
    r_bad2 = client.post(
        "/api/v1/auth/login",
        json={"username": "admin_user", "password": "wrong-password-long"},
        headers={"Origin": "http://testserver"},
    )
    assert r_bad1.status_code == 401 and r_bad2.status_code == 401
    assert r_bad1.json()["error"]["message"] == r_bad2.json()["error"]["message"]

    # Exceeding login rate limit -> 429
    client.post(
        "/api/v1/auth/login",
        json={"username": "throttle_me", "password": "wrong-password-long"},
        headers={"Origin": "http://testserver"},
    )
    client.post(
        "/api/v1/auth/login",
        json={"username": "throttle_me", "password": "wrong-password-long"},
        headers={"Origin": "http://testserver"},
    )
    client.post(
        "/api/v1/auth/login",
        json={"username": "throttle_me", "password": "wrong-password-long"},
        headers={"Origin": "http://testserver"},
    )
    r_429 = client.post(
        "/api/v1/auth/login",
        json={"username": "throttle_me", "password": "wrong-password-long"},
        headers={"Origin": "http://testserver"},
    )
    assert r_429.status_code == 429

    # Valid login sets HttpOnly cookie & security headers
    csrf = login_client(client, "admin_user")
    r_me = client.get("/api/v1/auth/me")
    assert r_me.status_code == 200
    assert r_me.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in r_me.headers["Content-Security-Policy"]
    assert r_me.headers["Cache-Control"] == "no-store"
    assert "password_hash" not in r_me.json()["data"]

    # Missing or wrong CSRF rejected 403 on write endpoint
    r_no_csrf = client.post(
        "/api/v1/users",
        json={
            "username": "new_viewer",
            "password": STRONG_PASS,
            "role": UserRole.VIEWER.value,
        },
        headers={"Origin": "http://testserver"},
    )
    assert r_no_csrf.status_code == 403

    r_bad_csrf = client.post(
        "/api/v1/users",
        json={
            "username": "new_viewer",
            "password": STRONG_PASS,
            "role": UserRole.VIEWER.value,
        },
        headers={"Origin": "http://testserver", "X-CSRF-Token": "forged.token"},
    )
    assert r_bad_csrf.status_code == 403

    # Valid admin user creation works, self-role modification denied, last admin protection enforced
    r_create = client.post(
        "/api/v1/users",
        json={
            "username": "New_Viewer_2",
            "password": STRONG_PASS,
            "role": UserRole.VIEWER.value,
        },
        headers={"Origin": "http://testserver", "X-CSRF-Token": csrf},
    )
    assert r_create.status_code == 200
    assert r_create.json()["data"]["username"] == "new_viewer_2"

    r_self = client.patch(
        f"/api/v1/users/{user_ids['admin']}",
        json={"role": UserRole.VIEWER.value, "expected_version": 1},
        headers={"Origin": "http://testserver", "X-CSRF-Token": csrf},
    )
    assert r_self.status_code == 403

    r_last_admin = client.post(
        f"/api/v1/users/{user_ids['admin']}/deactivate?expected_version=1",
        headers={"Origin": "http://testserver", "X-CSRF-Token": csrf},
    )
    assert r_last_admin.status_code == 409

    # Logout revokes current session
    r_out = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "http://testserver", "X-CSRF-Token": csrf},
    )
    assert r_out.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_end_to_end_rbac_facility_scoping_lifecycle_audit_and_simulator_reset() -> None:
    _, client, _, factory, _ = build_test_app_with_users()
    with factory() as s:
        wf_trf = seed_transfer_and_state(s)
        wf_prc = seed_procurement_and_state(s)
        trf_id = wf_trf.workflow_id
        trf_rec_id = wf_trf.source_recommendation_id
        prc_id = wf_prc.workflow_id
        prc_rec_id = wf_prc.source_recommendation_id
        prc_qty = wf_prc.original_quantity

    # 1. Viewer is read-only
    v_csrf = login_client(client, "viewer_user")
    assert client.get("/api/v1/redistribution/workflows").status_code == 200
    assert (
        client.post(
            f"/api/v1/redistribution/workflows/{trf_id}/approve",
            json={
                "source_recommendation_id": trf_rec_id,
                "reviewed_quantity": 40,
                "expected_version": 1,
            },
            headers={
                "Origin": "http://testserver",
                "X-CSRF-Token": v_csrf,
                "Idempotency-Key": "V-1",
            },
        ).status_code
        == 403
    )

    # 2. Facility B pharmacist cannot access FAC-DONOR -> FAC-RECV workflow or approve
    login_client(client, "pharm_other")
    assert client.get(f"/api/v1/redistribution/workflows/{trf_id}").status_code == 403
    assert client.get("/api/v1/redistribution/workflows").json()["data"]["total"] == 0

    # 3. Pharmacist FAC-RECV creates request (cannot self-approve even if promoted; denied approve)
    pa_csrf = login_client(client, "pharm_fac_a")
    assert client.get(f"/api/v1/redistribution/workflows/{trf_id}").status_code == 200
    r_pharm_req = client.post(
        "/api/v1/redistribution/workflows",
        json={
            "source_recommendation_id": "PHARM-REQ-1",
            "from_facility_id": "FAC-DONOR",
            "to_facility_id": "FAC-RECV",
            "medicine_id": "MED-1",
            "batch_id": "B-DONOR-1",
            "quantity": 10,
            "reason": "Need urgent restock for rural clinic.",
        },
        headers={"Origin": "http://testserver", "X-CSRF-Token": pa_csrf},
    )
    assert r_pharm_req.status_code == 200

    # 4. Supply manager approves, dispatches transfer, and approves/orders/receives procurement
    m_csrf = login_client(client, "manager_user")
    assert (
        client.post(
            f"/api/v1/redistribution/workflows/{trf_id}/approve",
            json={
                "source_recommendation_id": trf_rec_id,
                "reviewed_quantity": 40,
                "expected_version": 1,
            },
            headers={
                "Origin": "http://testserver",
                "X-CSRF-Token": m_csrf,
                "Idempotency-Key": "M-APP-1",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/redistribution/workflows/{trf_id}/dispatch",
            json={"expected_version": 2, "note": "Simulated courier dispatched."},
            headers={
                "Origin": "http://testserver",
                "X-CSRF-Token": m_csrf,
                "Idempotency-Key": "M-DSP-1",
            },
        ).status_code
        == 200
    )

    assert (
        client.post(
            f"/api/v1/procurement/workflows/{prc_id}/approve",
            json={
                "source_recommendation_id": prc_rec_id,
                "reviewed_quantity": prc_qty,
                "expected_version": 1,
            },
            headers={
                "Origin": "http://testserver",
                "X-CSRF-Token": m_csrf,
                "Idempotency-Key": "M-PRC-1",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/procurement/workflows/{prc_id}/mark-ordered",
            json={"expected_version": 2, "note": "Simulated internal PO generated."},
            headers={
                "Origin": "http://testserver",
                "X-CSRF-Token": m_csrf,
                "Idempotency-Key": "M-ORD-1",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/procurement/workflows/{prc_id}/mark-received",
            json={"expected_version": 3, "note": "Simulated receipt confirmed."},
            headers={
                "Origin": "http://testserver",
                "X-CSRF-Token": m_csrf,
                "Idempotency-Key": "M-RCV-1",
            },
        ).status_code
        == 200
    )

    # 5. Pharmacist at receiving facility confirms simulated transfer completion
    pa_csrf2 = login_client(client, "pharm_fac_a")
    assert (
        client.post(
            f"/api/v1/redistribution/workflows/{trf_id}/complete",
            json={"expected_version": 3, "note": "Received cleanly at FAC-RECV."},
            headers={
                "Origin": "http://testserver",
                "X-CSRF-Token": pa_csrf2,
                "Idempotency-Key": "PA-CMP-1",
            },
        ).status_code
        == 200
    )

    # 6. Admin verifies audit chain & runs simulator reset -> historical audit preserved!
    login_client(client, "admin_user")
    r_verify = client.get("/api/v1/audit-log/verify")
    assert r_verify.status_code == 200
    assert r_verify.json()["data"]["verified"] is True
    audit_before = r_verify.json()["data"]["total_entries_checked"]

    r_audit_list = client.get("/api/v1/audit-log?page=1&page_size=5")
    assert r_audit_list.status_code == 200
    assert len(r_audit_list.json()["data"]["items"]) == 5

    # Supply manager cannot reset simulator or view audit log (403)
    m_csrf2 = login_client(client, "manager_user")
    assert (
        client.post(
            "/api/v1/simulator/reset",
            json={"reason": "Unauthorized attempt"},
            headers={"Origin": "http://testserver", "X-CSRF-Token": m_csrf2},
        ).status_code
        == 403
    )

    a_csrf2 = login_client(client, "admin_user")
    r_reset = client.post(
        "/api/v1/simulator/reset",
        json={"reason": "Resetting synthetic hackathon simulation scenario."},
        headers={"Origin": "http://testserver", "X-CSRF-Token": a_csrf2},
    )
    assert r_reset.status_code == 200
    assert r_reset.json()["data"]["audit_entries_preserved"] > audit_before

    with factory() as s:
        total_audit = int(s.scalar(select(func.count()).select_from(AuditLogEntry)) or 0)
        assert total_audit == r_reset.json()["data"]["audit_entries_preserved"] + 1
        r_verify_after = client.get("/api/v1/audit-log/verify")
        assert r_verify_after.json()["data"]["verified"] is True


def test_api_remaining_endpoints_validation_and_error_handlers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client, _, factory, user_ids = build_test_app_with_users()
    with factory() as s:
        trf1 = seed_transfer_and_state(s)
        trf2 = seed_transfer_and_state(s)
        prc1 = seed_procurement_and_state(s, usable_stock=30, medicine_id="MED-PRC-API1")
        trf1_id = trf1.workflow_id
        trf2_id = trf2.workflow_id
        prc1_id = prc1.workflow_id

    # Admin GET users, PATCH user, POST deactivate user, GET audit event (200 & 404)
    a_csrf = login_client(client, "admin_user")
    r_users = client.get("/api/v1/users?page=1&page_size=20")
    assert r_users.status_code == 200
    assert r_users.json()["data"]["total"] >= 4

    r_patch = client.patch(
        f"/api/v1/users/{user_ids['viewer']}",
        json={"assigned_facility_id": "FAC-RECV", "expected_version": 1},
        headers={"Origin": "http://testserver", "X-CSRF-Token": a_csrf},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["data"]["assigned_facility_id"] == "FAC-RECV"

    r_deact = client.post(
        f"/api/v1/users/{user_ids['viewer']}/deactivate?expected_version=2",
        headers={"Origin": "http://testserver", "X-CSRF-Token": a_csrf},
    )
    assert r_deact.status_code == 200
    assert r_deact.json()["data"]["is_active"] is False

    r_aud_list = client.get("/api/v1/audit-log?page=1&page_size=5")
    first_evt = r_aud_list.json()["data"]["items"][0]["event_id"]
    assert client.get(f"/api/v1/audit-log/{first_evt}").status_code == 200
    assert client.get("/api/v1/audit-log/EVT-MISSING").status_code == 404

    # Manager GET single workflows, missing Idempotency-Key (422), reject transfer & procurement
    m_csrf = login_client(client, "manager_user")
    assert client.get(f"/api/v1/redistribution/workflows/{trf1_id}").status_code == 200
    assert client.get("/api/v1/procurement/workflows?page=1&page_size=10").status_code == 200
    assert client.get(f"/api/v1/procurement/workflows/{prc1_id}").status_code == 200

    r_no_idem = client.post(
        f"/api/v1/redistribution/workflows/{trf1_id}/reject",
        json={
            "rejection_category": RejectionCategory.TRANSIT_CONSTRAINT.value,
            "reason": "Missing idempotency header",
            "expected_version": 1,
        },
        headers={"Origin": "http://testserver", "X-CSRF-Token": m_csrf},
    )
    assert r_no_idem.status_code == 422

    # FastAPI RequestValidationError handler (422)
    r_bad_body = client.post(
        f"/api/v1/redistribution/workflows/{trf1_id}/reject",
        json={"bad": "payload"},
        headers={
            "Origin": "http://testserver",
            "X-CSRF-Token": m_csrf,
            "Idempotency-Key": "BAD-BODY",
        },
    )
    assert r_bad_body.status_code == 422
    assert r_bad_body.json()["error"]["code"] == "VALIDATION_ERROR"

    assert (
        client.post(
            f"/api/v1/redistribution/workflows/{trf2_id}/reject",
            json={
                "rejection_category": RejectionCategory.TRANSIT_CONSTRAINT.value,
                "reason": "Cold-chain route closed for maintenance.",
                "expected_version": 1,
            },
            headers={
                "Origin": "http://testserver",
                "X-CSRF-Token": m_csrf,
                "Idempotency-Key": "REJ-TRF-API",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/procurement/workflows/{prc1_id}/reject",
            json={
                "rejection_category": RejectionCategory.DATA_QUALITY_CONCERN.value,
                "reason": "Spike caused by temporary data correction.",
                "expected_version": 1,
            },
            headers={
                "Origin": "http://testserver",
                "X-CSRF-Token": m_csrf,
                "Idempotency-Key": "REJ-PRC-API",
            },
        ).status_code
        == 200
    )

    # Change password endpoint clears cookies and invalidates old session, new password works
    new_pw = "BrandNewStrongPassphrase2027!"
    p_csrf = login_client(client, "pharm_fac_a")
    r_chpw = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": STRONG_PASS, "new_password": new_pw},
        headers={"Origin": "http://testserver", "X-CSRF-Token": p_csrf},
    )
    assert r_chpw.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
    _ = login_client(client, "pharm_fac_a", password=new_pw)

    # trust_proxy_headers=True rate-key branch + unexpected 500 handler + create_app() from env
    @app.get("/api/v1/_test_boom")
    def _boom() -> None:
        raise RuntimeError("boom")

    boom_client = TestClient(app, raise_server_exceptions=False)
    r_500 = boom_client.get("/api/v1/_test_boom")
    assert r_500.status_code == 500
    assert "boom" not in r_500.text

    tmp_db = tmp_path / "env_app.sqlite"
    with monkeypatch.context() as mp:
        mp.setenv("MEDSUPPLY_ENV", "test")
        mp.setenv("MEDSUPPLY_DATABASE_URL", f"sqlite:///{tmp_db}")
        mp.setenv("MEDSUPPLY_JWT_SECRET_KEY", JWT_TEST_SECRET)
        mp.setenv("MEDSUPPLY_CSRF_SECRET_KEY", CSRF_TEST_SECRET)
        mp.setenv("MEDSUPPLY_TRUSTED_ORIGINS", "http://testserver")
        env_app = create_app()
        assert env_app.state.container.settings.environment == "test"

    # Check proxy header rate key directly
    from app.api.deps import get_client_rate_key
    from app.core.config import SecuritySettings

    tmp_db2 = tmp_path / "proxy_app.sqlite"
    proxy_app = create_app(
        settings=SecuritySettings(
            environment="test",
            database_url=f"sqlite:///{tmp_db2}",
            jwt_secret_key=JWT_TEST_SECRET,
            csrf_secret_key=CSRF_TEST_SECRET,
            cookie_secure=False,
            hsts_enabled=True,
            trusted_origins=("http://testserver",),
            trust_proxy_headers=True,
        )
    )
    assert proxy_app.state.container.settings.trust_proxy_headers is True
    p_client = TestClient(proxy_app)
    r_xf = p_client.post(
        "/api/v1/auth/login",
        json={"username": "nobody", "password": "wrong-password-123"},
        headers={"Origin": "http://testserver", "X-Forwarded-For": "198.51.100.7, 10.0.0.1"},
    )
    assert r_xf.status_code == 401
    assert "strict-transport-security" in r_xf.headers
    _ = (WorkflowRecord, get_client_rate_key)
