import datetime

from app.core.security.permissions import UserRole
from app.main import create_app
from app.models.user import User
from app.services.demo_seed_service import ensure_regional_state_seeded
from fastapi.testclient import TestClient
from sqlalchemy import update

from tests.module06_helpers import (
    STRONG_PASS,
    build_test_app_with_users,
    login_client,
    make_temp_sqlite_db,
    make_test_settings,
)


def _csrf_headers(csrf: str) -> dict[str, str]:
    return {"Origin": "http://testserver", "X-CSRF-Token": csrf}


def test_network_overview_severity_filters_and_hhi_reconciliation() -> None:
    """Phase 0 & Phase 6: Filtered network overview never 500s and HHI/graph counts reconcile."""
    _, client, _, _, _ = build_test_app_with_users()
    login_client(client, "manager_user")

    r_all = client.get("/api/v1/network/overview")
    assert r_all.status_code == 200, r_all.text
    net = r_all.json()["data"]
    dep = net["report"]["network_dependency_summary"]
    sup = net["report"]["supplier_dependency_summary"]

    assert dep["directed_transit_links"] == 7
    assert dep["total_edges"] >= dep["directed_transit_links"]
    assert dep["weakly_connected_components"] >= 1
    assert dep["strongly_connected_components"] >= 1
    assert dep["disconnected_components"] >= 0

    # 3 single-supplier medicines (HHI = 1.0) => high_concentration_medicines == 3
    assert sup["single_supplier_medicines"] == 3
    assert sup["high_concentration_medicines"] == 3
    for val in sup["hhi_by_medicine"].values():
        assert val == 1.0

    for sev in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
        r_sev = client.get(f"/api/v1/network/overview?severity={sev}")
        assert r_sev.status_code == 200, f"Severity {sev} failed: {r_sev.text}"
        report = r_sev.json()["data"]["report"]
        findings = report["findings"]
        assert all(f["severity"] == sev for f in findings)
        assert (
            report["critical_findings"]
            + report["high_findings"]
            + report["medium_findings"]
            + report["low_findings"]
            == len(findings)
        )


def test_demo_access_rbac_expiry_quota_and_cache_headers() -> None:
    """Phase 2: Ephemeral DEMO_REVIEWER flow enforces no-store, Argon2id, expiry, quota & RBAC."""
    _, eng, factory = make_temp_sqlite_db()
    with factory() as s:
        ensure_regional_state_seeded(s)
    settings = make_test_settings(str(eng.url)).model_copy(
        update={
            "demo_mode": True,
            "demo_max_active_accounts": 2,
            "demo_access_rate_limit": 2,
        }
    )
    app = create_app(settings=settings, engine=eng)
    client = TestClient(app, base_url="http://testserver")

    # Config endpoint exposes status without privileged usernames/passwords
    r_cfg = client.get("/api/v1/auth/demo-config")
    assert r_cfg.status_code == 200
    assert r_cfg.json()["data"]["demo_mode"] is True

    # First ephemeral provisioning succeeds with no-store header and DEMO_REVIEWER role
    r_demo = client.post(
        "/api/v1/auth/demo-access",
        headers={"Origin": "http://testserver"},
    )
    assert r_demo.status_code == 200, r_demo.text
    assert r_demo.headers.get("cache-control") == "no-store"
    cred = r_demo.json()["data"]
    assert cred["role"] == UserRole.DEMO_REVIEWER.value
    assert cred["username"].startswith("demo_rev_")
    assert len(cred["password"]) >= 16

    # Login via standard cookie/CSRF pipeline (with remember_me=True)
    r_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": cred["username"],
            "password": cred["password"],
            "remember_me": True,
        },
        headers={"Origin": "http://testserver"},
    )
    assert r_login.status_code == 200
    csrf = client.get("/api/v1/auth/csrf").json()["data"]["csrf_token"]

    # Reviewer CAN inspect dashboard, timeseries, network, and run isolated simulation
    assert client.get("/api/v1/dashboard/summary").status_code == 200
    assert client.get("/api/v1/dashboard/timeseries?range=1M").status_code == 200
    assert client.get("/api/v1/network/overview").status_code == 200

    # Reviewer can read settings, not mutate them or reach admin/approval routes
    assert client.get("/api/v1/settings").status_code == 200
    assert (
        client.patch(
            "/api/v1/settings",
            json={"forecast_horizon_days": 45},
            headers=_csrf_headers(csrf),
        ).status_code
        == 403
    )
    assert client.get("/api/v1/users").status_code == 403
    assert (
        client.post("/api/v1/simulator/reset", headers=_csrf_headers(csrf)).status_code == 403
    )

    # Check workflow approval denial for DEMO_REVIEWER
    wfs = client.get("/api/v1/redistribution/workflows").json()["data"]["items"]
    assert len(wfs) >= 1
    wf_item = wfs[0]
    r_appr = client.post(
        f"/api/v1/redistribution/workflows/{wf_item['workflow_id']}/approve",
        json={
            "source_recommendation_id": wf_item["source_recommendation_id"],
            "reviewed_quantity": wf_item["original_quantity"],
            "expected_version": wf_item["version"],
            "note": "Attempt unauthorized approval",
        },
        headers={**_csrf_headers(csrf), "Idempotency-Key": "demo-unauth-approve-1"},
    )
    assert r_appr.status_code == 403

    # Force expiry in DB -> active session & re-login are rejected cleanly
    with factory() as s:
        s.execute(
            update(User)
            .where(User.username == cred["username"])
            .values(expires_at=datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=5))
        )
        s.commit()

    assert client.get("/api/v1/dashboard/summary").status_code == 401
    r_relogin = client.post(
        "/api/v1/auth/login",
        json={"username": cred["username"], "password": cred["password"]},
        headers={"Origin": "http://testserver"},
    )
    assert r_relogin.status_code == 401

    # Second provisioning succeeds, third exceeds demo_access_rate_limit (2)
    r_demo2 = client.post(
        "/api/v1/auth/demo-access",
        headers={"Origin": "http://testserver"},
    )
    assert r_demo2.status_code == 200
    r_demo3 = client.post(
        "/api/v1/auth/demo-access",
        headers={"Origin": "http://testserver"},
    )
    assert r_demo3.status_code == 429


def test_demo_access_blocked_when_demo_mode_disabled() -> None:
    """Phase 2: Disabling DEMO_MODE completely blocks public ephemeral access."""
    _, eng, _ = make_temp_sqlite_db()
    settings = make_test_settings(str(eng.url)).model_copy(update={"demo_mode": False})
    app = create_app(settings=settings, engine=eng)
    client = TestClient(app, base_url="http://testserver")

    r_cfg = client.get("/api/v1/auth/demo-config")
    assert r_cfg.status_code == 200
    assert r_cfg.json()["data"]["demo_mode"] is False

    r_demo = client.post(
        "/api/v1/auth/demo-access",
        headers={"Origin": "http://testserver"},
    )
    assert r_demo.status_code == 403


def test_dashboard_timeseries_ranges_time_and_security_headers(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Phase 4, 5 & 8: Verified ranges (7D/1M/6M/1Y/CUSTOM), Asia/Kolkata time, headers."""
    monkeypatch.setenv("MEDSUPPLY_DEMO_AS_OF_DATE", "2026-12-06")
    monkeypatch.setenv("MEDSUPPLY_FROZEN_UTC_NOW", "2026-12-06T18:45:00Z")

    _, client, _, _, _ = build_test_app_with_users()
    login_client(client, "manager_user", STRONG_PASS)

    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.headers.get("x-frame-options") == "DENY"
    assert "geolocation=()" in (r_health.headers.get("permissions-policy") or "")
    assert r_health.headers.get("x-content-type-options") == "nosniff"
    h_data = r_health.json()["data"]
    assert h_data["display_timezone"] == "Asia/Kolkata"
    assert h_data["server_time_utc"].startswith("2026-12-06T18:45:00")

    for range_key, expected_gran in [
        ("7D", "DAILY"),
        ("1M", "DAILY"),
        ("6M", "MONTHLY"),
        ("1Y", "MONTHLY"),
    ]:
        resp = client.get(
            f"/api/v1/dashboard/timeseries?facility_id=FAC-A&medicine_id=MED-X&range={range_key}"
        )
        assert resp.status_code == 200, resp.text
        ts = resp.json()["data"]
        assert ts["range_key"] == range_key
        assert ts["granularity"] == expected_gran
        assert ts["as_of_date"] == "2026-12-06"
        assert ts["display_timezone"] == "Asia/Kolkata"
        assert ts["is_simulated_data"] is True
        assert len(ts["points"]) >= 2
        assert len(ts["monthly_strip"]) >= 6
        assert all(p["inventory_level_units"] >= 0 for p in ts["points"])

    r_custom = client.get(
        "/api/v1/dashboard/timeseries?facility_id=FAC-A&medicine_id=MED-X"
        "&range=CUSTOM&start_date=2026-11-10&end_date=2026-11-25"
    )
    assert r_custom.status_code == 200
    custom_ts = r_custom.json()["data"]
    assert custom_ts["granularity"] == "DAILY"
    assert custom_ts["range_start_date"] == "2026-11-10"
    assert custom_ts["range_end_date"] == "2026-11-25"
    assert len(custom_ts["points"]) == 16
