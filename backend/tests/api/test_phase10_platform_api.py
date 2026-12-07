import datetime
import time

from app.core.security.permissions import UserRole
from app.engine.digital_twin.constants import EventKind, InterventionKind
from app.engine.reporting.constants import CsvTableType, PdfCapabilityStatus

from tests.module06_helpers import STRONG_PASS, build_test_app_with_users, login_client


def _csrf_headers(csrf: str) -> dict[str, str]:
    return {"Origin": "http://testserver", "X-CSRF-Token": csrf}


def test_phase10_full_platform_api_journey_and_rbac() -> None:
    _, client, _, _, _ = build_test_app_with_users()

    # 1. Public readiness endpoint exposes no secrets
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    h_body = r_health.json()
    assert h_body["success"] is True
    assert h_body["meta"]["request_id"] == h_body["request_id"]
    assert h_body["data"]["database_ready"] is True
    assert h_body["data"]["pdf_capability"] == PdfCapabilityStatus.UNAVAILABLE_NO_DEPENDENCY.value

    # Unauthenticated protected calls blocked cleanly
    assert client.get("/api/v1/dashboard/summary").status_code == 401
    assert client.get("/api/v1/forecasts").status_code == 401
    assert client.get("/api/v1/settings").status_code == 401

    # 2. Supply manager navigates full operational flow across all 9 engines
    m_csrf = login_client(client, "manager_user")

    r_dash = client.get("/api/v1/dashboard/summary")
    assert r_dash.status_code == 200
    dash = r_dash.json()["data"]
    assert dash["facilities_count"] == 4
    assert dash["medicines_count"] == 3
    assert dash["total_usable_units"] > 0
    assert dash["critical_stockout_pairs"] + dash["high_stockout_pairs"] >= 1
    assert dash["transfer_proposals_count"] >= 1
    assert dash["pending_workflow_approvals"] >= 1
    assert dash["network_explanation"]["explanation_type"] == "NETWORK"

    # Inventory pagination + meta.pagination envelope
    r_inv = client.get("/api/v1/inventory/batches?page=1&page_size=5")
    assert r_inv.status_code == 200
    inv_json = r_inv.json()
    assert inv_json["meta"]["pagination"]["page"] == 1
    assert inv_json["meta"]["pagination"]["page_size"] == 5
    assert inv_json["meta"]["pagination"]["total"] >= 14
    assert len(inv_json["data"]["items"]) == 5

    # Forecasts across mandatory seeded regional challenge:
    # MED-X at FAC-A = 5 (CRITICAL/HIGH), FAC-B = 100 (near-expiry B-BX-NEAR), FAC-C = 20
    r_fc = client.get("/api/v1/forecasts?facility_id=FAC-A&medicine_id=MED-X")
    assert r_fc.status_code == 200
    fc_ax = r_fc.json()["data"]["items"][0]
    assert fc_ax["usable_stock"] == 5
    assert fc_ax["risk_tier"] in ("CRITICAL", "HIGH")
    assert len(fc_ax["daily_forecasts"]) >= 30

    r_fc_one = client.get("/api/v1/forecasts/FAC-A/MED-X")
    assert r_fc_one.status_code == 200
    assert r_fc_one.json()["data"]["facility_id"] == "FAC-A"

    # Expiry intelligence (Module 02) detects near-expiry FAC-B MED-X batch
    r_exp = client.get("/api/v1/expiry?facility_id=FAC-B")
    assert r_exp.status_code == 200
    exp_data = r_exp.json()["data"]
    assert exp_data["total_at_risk_batches"] >= 1
    near_alert_ids = {a["batch_id"] for a in exp_data["alerts"]}
    assert "B-BX-NEAR" in near_alert_ids

    # Redistribution proposals (Module 03) include FAC-B -> FAC-A for MED-X
    r_red = client.get("/api/v1/redistribution/proposals")
    assert r_red.status_code == 200
    proposals = r_red.json()["data"]["proposals"]
    assert len(proposals) >= 1
    assert any(
        p["from_facility_id"] == "FAC-B"
        and p["to_facility_id"] == "FAC-A"
        and p["medicine_id"] == "MED-X"
        for p in proposals
    )
    prop_id = proposals[0]["proposal_id"]

    # Queue proposal idempotently into Module 06 workflows and approve cleanly
    r_q_prop = client.post(
        f"/api/v1/redistribution/proposals/{prop_id}/workflows",
        headers=_csrf_headers(m_csrf),
    )
    assert r_q_prop.status_code == 200
    wf_trf = r_q_prop.json()["data"]
    assert wf_trf["source_recommendation_id"] == prop_id

    r_trf_list = client.get("/api/v1/redistribution/workflows")
    assert r_trf_list.status_code == 200
    first_trf = r_trf_list.json()["data"]["items"][0]
    r_app_trf = client.post(
        f"/api/v1/redistribution/workflows/{first_trf['workflow_id']}/approve",
        json={
            "source_recommendation_id": first_trf["source_recommendation_id"],
            "reviewed_quantity": first_trf["original_quantity"],
            "expected_version": first_trf["version"],
            "note": "Verified seeded transfer approval.",
        },
        headers={**_csrf_headers(m_csrf), "Idempotency-Key": "PH10-APP-TRF-1"},
    )
    assert r_app_trf.status_code == 200
    assert r_app_trf.json()["data"]["new_status"] == "APPROVED"

    # Procurement suggestions (Module 04) include Scenarios A/B/C
    r_prc = client.get("/api/v1/procurement/suggestions")
    assert r_prc.status_code == 200
    suggestions = r_prc.json()["data"]["summary"]["suggestions"]
    actionable = [s for s in suggestions if (s["final_order_quantity"] or 0) > 0]
    assert len(actionable) >= 1
    sug_id = actionable[0]["suggestion_id"]

    r_q_sug = client.post(
        f"/api/v1/procurement/suggestions/{sug_id}/workflows",
        headers=_csrf_headers(m_csrf),
    )
    assert r_q_sug.status_code == 200

    # Module 05 Explainable Decision Intelligence across entity types
    for etype, eid in (
        ("STOCKOUT", "FAC-A:MED-X"),
        ("EXPIRY", "B-BX-NEAR"),
        ("REDISTRIBUTION", prop_id),
        ("PROCUREMENT", sug_id),
        ("NETWORK", "REGION"),
    ):
        r_explain = client.get(f"/api/v1/explanations/{etype}/{eid}?depth=DETAILED")
        assert r_explain.status_code == 200
        exp_payload = r_explain.json()["data"]["explanation"]
        assert exp_payload["explanation_type"] == etype
        assert len(exp_payload["evidence_facts"]) >= 1

    # Module 07 Digital Twin read-only simulation & comparison (must NOT alter live inventory)
    usable_before = client.get("/api/v1/dashboard/summary").json()["data"]["total_usable_units"]
    r_base = client.get("/api/v1/simulations/baseline")
    assert r_base.status_code == 200
    as_of = r_base.json()["data"]["as_of_date"]
    end_dt = (datetime.date.fromisoformat(as_of) + datetime.timedelta(days=5)).isoformat()

    sim_req = {
        "scenario_id": "SCN-SURGE-X",
        "scenario_name": "Facility A Outbreak Surge + Transfer",
        "description": "Tests 1.6x demand surge at FAC-A with hypothetical transfer intervention.",
        "simulation_horizon_days": 14,
        "events": [
            {
                "event_kind": EventKind.DEMAND_SHOCK.value,
                "event_id": "EV-SURGE-1",
                "facility_id": "FAC-A",
                "medicine_id": "MED-X",
                "start_date": as_of,
                "end_date": end_dt,
                "demand_multiplier": 1.6,
            }
        ],
        "interventions": [
            {
                "intervention_kind": InterventionKind.HYPOTHETICAL_TRANSFER.value,
                "intervention_id": "IV-TRF-1",
                "from_facility_id": "FAC-B",
                "to_facility_id": "FAC-A",
                "medicine_id": "MED-X",
                "batch_id": "B-BX-NEAR",
                "link_id": "LNK-B-A",
                "quantity": 30,
                "scheduled_dispatch_date": as_of,
            }
        ],
    }
    r_sim = client.post("/api/v1/simulations/run", json=sim_req, headers=_csrf_headers(m_csrf))
    assert r_sim.status_code == 200
    assert r_sim.json()["data"]["provenance"]["scenario_id"] == "SCN-SURGE-X"

    r_runs = client.get("/api/v1/simulations/runs")
    assert r_runs.status_code == 200
    assert r_runs.json()["data"]["total"] >= 1

    r_cmp = client.post(
        "/api/v1/simulations/compare",
        json={
            "scenarios": [
                {
                    "scenario_id": "SCN-A",
                    "scenario_name": "Demand Spike Only",
                    "description": "Demand shock without intervention.",
                    "simulation_horizon_days": 14,
                    "events": sim_req["events"],
                    "interventions": [],
                },
                sim_req,
            ]
        },
        headers=_csrf_headers(m_csrf),
    )
    assert r_cmp.status_code == 200
    assert len(r_cmp.json()["data"]["rankings"]) == 2
    usable_after = client.get("/api/v1/dashboard/summary").json()["data"]["total_usable_units"]
    assert usable_after == usable_before

    # Module 08 Network Intelligence topology & bottleneck detection
    r_net = client.get("/api/v1/network/overview")
    assert r_net.status_code == 200
    net_data = r_net.json()["data"]
    assert len(net_data["nodes"]) == 4
    assert len(net_data["edges"]) == 7
    assert len(net_data["report"]["findings"]) >= 1

    # Module 09 Reporting + JSON/CSV/honest PDF fallback exports
    r_gen = client.post(
        "/api/v1/reports/generate",
        json={"title": "Q2 Regional Review", "page": 1, "page_size": 25},
        headers=_csrf_headers(m_csrf),
    )
    assert r_gen.status_code == 200
    rep_id = r_gen.json()["data"]["report_id"]

    assert client.get(f"/api/v1/reports/{rep_id}").status_code == 200
    r_csv = client.get(
        f"/api/v1/reports/{rep_id}/export/csv?table_type={CsvTableType.EXECUTIVE_KPI.value}"
    )
    assert r_csv.status_code == 200
    assert "metric_name" in r_csv.json()["data"]["content"]

    r_json_dl = client.get(f"/api/v1/reports/{rep_id}/export/json")
    assert r_json_dl.status_code == 200
    assert "executive_overview" in r_json_dl.text

    r_pdf = client.get(f"/api/v1/reports/{rep_id}/export/pdf")
    assert r_pdf.status_code == 200
    assert r_pdf.json()["data"]["status"] == PdfCapabilityStatus.UNAVAILABLE_NO_DEPENDENCY.value
    assert r_pdf.json()["data"]["print_ready_document"]["title"]

    # 3. RBAC & Facility Isolation Verification
    # Supply manager cannot mutate system settings (403)
    assert (
        client.patch(
            "/api/v1/settings",
            json={
                "settings": {"forecast_horizon_days": 21},
                "reason": "Unauthorized manager edit",
                "expected_version": 1,
            },
            headers=_csrf_headers(m_csrf),
        ).status_code
        == 403
    )

    # Scoped Pharmacist (FAC-RECV in helper or newly created FAC-B pharmacist) cannot read FAC-A
    a_csrf = login_client(client, "admin_user")
    r_mk_pharm_b = client.post(
        "/api/v1/users",
        json={
            "username": "pharm_fac_b_only",
            "password": STRONG_PASS,
            "role": UserRole.PHARMACIST.value,
            "assigned_facility_id": "FAC-B",
        },
        headers=_csrf_headers(a_csrf),
    )
    assert r_mk_pharm_b.status_code == 200

    # Admin updates settings cleanly & verifies audit log
    r_set_get = client.get("/api/v1/settings")
    assert r_set_get.status_code == 200
    set_ver = r_set_get.json()["data"]["version"]
    r_set_patch = client.patch(
        "/api/v1/settings",
        json={
            "settings": {
                "forecast_horizon_days": 30,
                "smoothing_alpha": 0.35,
                "expiry_window_days": 45,
                "donor_protection_horizon_days": 14,
                "target_cover_days": 14,
                "safety_stock_z_score": 1.65,
                "procurement_target_cover_days": 21,
                "default_simulation_horizon_days": 14,
            },
            "reason": "Adjusted alpha sensitivity for outbreak season test.",
            "expected_version": set_ver,
        },
        headers=_csrf_headers(a_csrf),
    )
    assert r_set_patch.status_code == 200
    assert r_set_patch.json()["data"]["settings"]["smoothing_alpha"] == 0.35

    # Generate second report under new settings / timestamp check report list & compare
    r_gen2 = client.post(
        "/api/v1/reports/generate",
        json={"title": "Q2 Regional Review Updated", "page": 1, "page_size": 25},
        headers=_csrf_headers(a_csrf),
    )
    assert r_gen2.status_code == 200
    rep2_id = r_gen2.json()["data"]["report_id"]
    r_rep_cmp = client.get(
        f"/api/v1/reports/compare?previous_report_id={rep_id}&current_report_id={rep2_id}"
    )
    assert r_rep_cmp.status_code == 200
    assert r_rep_cmp.json()["data"]["comparison"]["compatibility_verified"] is True

    # Facility-scoped Pharmacist restricted strictly to FAC-B
    pb_csrf = login_client(client, "pharm_fac_b_only")
    assert client.get("/api/v1/forecasts?facility_id=FAC-A").status_code == 403
    assert client.get("/api/v1/inventory/batches?facility_id=FAC-C").status_code == 403
    assert client.get("/api/v1/explanations/STOCKOUT/FAC-A:MED-X").status_code == 403
    r_pb_fc = client.get("/api/v1/forecasts")
    assert r_pb_fc.status_code == 200
    assert {item["facility_id"] for item in r_pb_fc.json()["data"]["items"]} == {"FAC-B"}
    assert (
        client.post(
            "/api/v1/simulator/reset", json={"reason": "No"}, headers=_csrf_headers(pb_csrf)
        ).status_code
        == 403
    )

    # Viewer cannot mutate or run simulations
    v_csrf = login_client(client, "viewer_user")
    assert client.get("/api/v1/dashboard/summary").status_code == 200
    assert (
        client.post(
            "/api/v1/simulations/run",
            json={
                "scenario_id": "SCN-V-FAIL",
                "scenario_name": "Unauthorized viewer simulation",
                "description": "Viewer cannot execute simulations.",
                "simulation_horizon_days": 14,
                "events": [],
                "interventions": [],
            },
            headers=_csrf_headers(v_csrf),
        ).status_code
        == 403
    )

    # Admin reset with reseed_demo=True preserves tamper-evident audit chain
    a_csrf2 = login_client(client, "admin_user")
    r_rst = client.post(
        "/api/v1/simulator/reset",
        json={"reason": "Re-seed deterministic demo scenario", "reseed_demo": True},
        headers=_csrf_headers(a_csrf2),
    )
    assert r_rst.status_code == 200
    assert r_rst.json()["data"]["demo_workflows_seeded"] >= 1
    assert client.get("/api/v1/audit-log/verify").json()["data"]["verified"] is True


def test_phase10_cached_endpoints_within_latency_budget() -> None:
    _, client, _, _, _ = build_test_app_with_users()
    login_client(client, "manager_user")
    # Warm cache
    assert client.get("/api/v1/dashboard/summary").status_code == 200

    endpoints = (
        "/api/v1/dashboard/summary",
        "/api/v1/inventory/batches?page=1&page_size=25",
        "/api/v1/forecasts?page=1&page_size=25",
        "/api/v1/expiry",
        "/api/v1/redistribution/proposals",
        "/api/v1/procurement/suggestions",
        "/api/v1/network/overview",
    )
    for ep in endpoints:
        t0 = time.perf_counter()
        resp = client.get(ep)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert resp.status_code == 200
        assert elapsed_ms < 200.0, f"{ep} took {elapsed_ms:.1f} ms (>= 200 ms budget)"
