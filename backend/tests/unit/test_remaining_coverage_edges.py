import dataclasses
import datetime

import pytest
from app.api.deps import require_any_permission
from app.core.security.permissions import Permission, UserRole
from app.db.migrations.runner import run_migrations
from app.engine.digital_twin import engine as dt_engine_mod
from app.engine.digital_twin.intervention import HypotheticalTransferIntervention
from app.engine.digital_twin.service import compare_scenarios, run_scenario_simulation
from app.engine.digital_twin.validation import DigitalTwinInvariantError
from app.engine.digital_twin.virtual_state import VirtualSupplyState
from app.engine.network_intelligence import domain as net_domain_mod
from app.engine.network_intelligence.domain import NetworkAnalysisConfig, NetworkAnalysisSnapshot
from app.engine.reporting.domain import ReportSnapshot
from app.engine.reporting.validation import ReportingCompatibilityError
from app.main import create_app
from app.models.regional_platform import RegionalStateRecord
from app.models.registration import UserRegistrationRequest
from app.models.user import User
from app.models.workflow import WorkflowRecord
from app.schemas.platform import GenerateReportRequest, PlatformSettingsConfig, RegionalWorldData
from app.schemas.registrations import RequestMoreInfoRequest
from app.services import demo_seed_service as seed_mod
from app.services import platform_service as ps_mod
from app.services.auth_service import (
    provision_demo_portal_account,
    sign_demo_regeneration_token,
)
from app.services.demo_seed_service import (
    build_seeded_regional_world,
    ensure_regional_state_seeded,
    sync_operational_state_and_seed_workflows,
)
from app.services.exceptions import ForbiddenError, WorkflowValidationError
from app.services.platform_service import (
    _enforce_actor_facilities,
    _resolve_scope,
    clear_bundle_cache,
    generate_and_store_report,
    get_inventory_batches,
    load_computed_bundle,
    queue_procurement_suggestion_workflow,
    queue_transfer_proposal_workflow,
)
from app.services.registration_service import (
    request_more_info_for_registration,
)
from app.services.revalidation_service import _load_regional_pair_context
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.engine.digital_twin.helpers import make_scenario, make_standard_two_facility_snapshot
from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot
from tests.engine.reporting.helpers import make_full_reporting_snapshot
from tests.module06_helpers import (
    STRONG_PASS,
    login_client,
    make_temp_sqlite_db,
    make_test_settings,
)


def test_deps_require_any_permission_and_auth_regen_and_sandbox_info() -> None:
    """Cover deps require_any_permission, auth missing prior user, and demo info."""
    _, eng, factory = make_temp_sqlite_db()
    run_migrations(eng)
    with factory() as s:
        ensure_regional_state_seeded(s)
    settings = make_test_settings(str(eng.url)).model_copy(
        update={"demo_mode": True, "demo_max_active_accounts": 30, "demo_access_rate_limit": 100}
    )
    app = create_app(settings=settings, engine=eng)
    pw_svc = app.state.container.password_service

    @app.post("/api/v1/test-any-perm")
    def _any_perm_route(
        _auth: object = Depends(
            require_any_permission(
                Permission.USERS_CREATE, Permission.SETTINGS_UPDATE, enforce_csrf_for_writes=False
            )
        ),
    ) -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(app, base_url="http://testserver")
    vw = client.post(
        "/api/v1/auth/demo-access",
        json={"role": UserRole.DEMO_VIEWER.value},
        headers={"Origin": "http://testserver"},
    ).json()["data"]
    vw_csrf = login_client(client, vw["username"], vw["password"])
    deny = client.post(
        "/api/v1/test-any-perm", headers={"Origin": "http://testserver", "X-CSRF-Token": vw_csrf}
    )
    assert deny.status_code == 403
    assert deny.json()["error"]["code"] == "INSUFFICIENT_PERMISSION"

    adm = client.post(
        "/api/v1/auth/demo-access",
        json={"role": UserRole.DEMO_ADMIN.value},
        headers={"Origin": "http://testserver"},
    ).json()["data"]
    adm_client = TestClient(app, base_url="http://testserver")
    adm_csrf = login_client(adm_client, adm["username"], adm["password"])
    allow = adm_client.post(
        "/api/v1/test-any-perm", headers={"Origin": "http://testserver", "X-CSRF-Token": adm_csrf}
    )
    assert allow.status_code == 200

    # Valid regeneration token referencing deleted prior user + own-sandbox info
    with factory() as s:
        demo_admin = s.query(User).filter(User.username == adm["username"]).one()
        sbx_reg = (
            s.query(UserRegistrationRequest)
            .filter(UserRegistrationRequest.sandbox_id == demo_admin.sandbox_id)
            .first()
        )
        assert sbx_reg is not None
        s.commit()

        info_res = request_more_info_for_registration(
            s,
            actor=demo_admin,
            registration_id=sbx_reg.id,
            payload=RequestMoreInfoRequest(
                prompt="Please confirm ward facility code", expected_version=sbx_reg.version
            ),
            request_id="REQ-OWN-SBX-INFO",
        )
        assert info_res.more_info_prompt is not None

        s.expunge_all()
        ghost_tok = sign_demo_regeneration_token(
            secret=settings.csrf_secret_key, user_id="USR-GHOST", sandbox_id="SBX-GHOST"
        )
        u_new, _, _, _ = provision_demo_portal_account(
            s,
            role=UserRole.DEMO_VIEWER,
            password_service=pw_svc,
            ttl_minutes=30,
            max_active_accounts=30,
            request_id="REQ-GHOST-TOK",
            regen_secret=settings.csrf_secret_key,
            regeneration_token=ghost_tok,
        )
        assert u_new.is_active is True


def test_platform_revalidation_and_seed_edges(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover remaining platform, revalidation, and demo seed edge branches."""
    _, eng, factory = make_temp_sqlite_db()
    run_migrations(eng)
    app = create_app(settings=make_test_settings(str(eng.url)), engine=eng)
    pw_svc = app.state.container.password_service

    with factory() as s:
        ensure_regional_state_seeded(s)
        admin = User(
            id="USR-ADM-FULL",
            username="adm.edges@medsupply.org",
            password_hash=pw_svc.hash_password(STRONG_PASS),
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
            version=1,
        )
        pharm_a = User(
            id="USR-PA-FULL",
            username="pharm.edges@medsupply.org",
            password_hash=pw_svc.hash_password(STRONG_PASS),
            role=UserRole.PHARMACIST.value,
            assigned_facility_id="FAC-A",
            is_active=True,
            token_version=1,
            version=1,
        )
        inactive_user = User(
            id="USR-INACT",
            username="inactive@medsupply.org",
            password_hash="h",
            role=UserRole.VIEWER.value,
            is_active=False,
            token_version=1,
            version=1,
        )
        s.add_all([admin, pharm_a, inactive_user])
        s.commit()

        # Empty target facilities early return & _resolve_scope inactive error
        _enforce_actor_facilities(admin, ())
        with pytest.raises(ForbiddenError):
            _resolve_scope(inactive_user)

        # Cache eviction on cache miss when _BUNDLE_CACHE is full
        clear_bundle_cache()
        bundle = load_computed_bundle(s)
        clear_bundle_cache()
        for idx in range(ps_mod._MAX_CACHE_ENTRIES + 1):
            ps_mod._BUNDLE_CACHE[f"evict-{idx}"] = bundle
        reloaded = load_computed_bundle(s)
        assert reloaded.cache_key in ps_mod._BUNDLE_CACHE

        # Revalidation mismatch returns None
        first_fc = bundle.forecasts[0]
        pair_batches = tuple(
            b
            for b in bundle.world.batches
            if b.facility_id == first_fc.facility_id and b.medicine_id == first_fc.medicine_id
        )
        assert (
            _load_regional_pair_context(
                s,
                facility_id=first_fc.facility_id,
                medicine_id=first_fc.medicine_id,
                as_of_date=bundle.world.as_of_date,
                expected_daily_demand=999999.0,
                inv_batches=pair_batches,
                horizon_days=7,
            )
            is None
        )

        # Inventory usable filter skipping expired batch & foreign facility batches
        st = s.query(RegionalStateRecord).first()
        assert st is not None
        world_data = RegionalWorldData.model_validate_json(st.snapshot_json)
        expired_b = world_data.batches[0].model_copy(
            update={
                "batch_id": "BAT-EXP-EDGE",
                "facility_id": "FAC-A",
                "expiry_date": world_data.as_of_date - datetime.timedelta(days=5),
            }
        )
        drop_med_id = world_data.medicines[-1].medicine_id
        world_with_exp = world_data.model_copy(
            update={
                "batches": world_data.batches + (expired_b,),
                "suppliers": tuple(
                    sup for sup in world_data.suppliers if sup.medicine_id != drop_med_id
                ),
                "supplier_deliveries": tuple(
                    d for d in world_data.supplier_deliveries if d.medicine_id != drop_med_id
                ),
                "supplier_shares": tuple(
                    sh for sh in world_data.supplier_shares if sh.medicine_id != drop_med_id
                ),
            }
        )
        st.snapshot_json = world_with_exp.model_dump_json()
        s.commit()
        clear_bundle_cache()

        inv_res = get_inventory_batches(s, actor=pharm_a, status_filter="usable")
        assert all(not item.is_expired and item.facility_id == "FAC-A" for item in inv_res.items)

        # Clear workflows and re-queue transfer & procurement + missing supplier error
        bundle2 = load_computed_bundle(s)
        s.query(WorkflowRecord).delete()
        s.commit()
        if bundle2.redistribution.proposals:
            q_trf = queue_transfer_proposal_workflow(
                s, actor=admin, proposal_id=bundle2.redistribution.proposals[0].proposal_id
            )
            assert q_trf.source_recommendation_id == bundle2.redistribution.proposals[0].proposal_id

        # Second call to sync_operational_state_and_seed_workflows sees existing rows -> 0
        assert (
            sync_operational_state_and_seed_workflows(
                s, world=world_with_exp, settings=PlatformSettingsConfig(), seed_workflows=True
            )
            == 0
        )
        s.commit()

        if bundle2.procurement.suggestions:
            sug_id = bundle2.procurement.suggestions[0].suggestion_id
            q_prc = queue_procurement_suggestion_workflow(s, actor=admin, suggestion_id=sug_id)
            assert q_prc.source_recommendation_id == sug_id

            # Delete workflows, refresh bundle cache key, and temporarily clear cached suppliers
            s.query(WorkflowRecord).delete()
            s.commit()
            bundle3 = load_computed_bundle(s)
            ps_mod._BUNDLE_CACHE[bundle3.cache_key] = dataclasses.replace(
                bundle3,
                world=bundle3.world.model_copy(update={"suppliers": ()}),
            )
            with pytest.raises(WorkflowValidationError) as exc_ns:
                queue_procurement_suggestion_workflow(s, actor=admin, suggestion_id=sug_id)
            assert exc_ns.value.code == "NO_SUPPLIER_AVAILABLE"
            clear_bundle_cache()

        # Generate identical report twice -> hits existing report early return
        req_rep = GenerateReportRequest(title="Idempotent Report Snapshot")
        r1 = generate_and_store_report(s, actor=admin, req=req_rep)
        r2 = generate_and_store_report(s, actor=admin, req=req_rep)
        assert r1.report_id == r2.report_id


def test_engine_domain_validation_and_invariant_edges(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover remaining network, reporting, and digital twin engine defensive/error branches."""
    # Network intelligence config + MAX_OBSERVATION_RECORDS check + digital_twin_comparisons
    with pytest.raises(ValueError):
        NetworkAnalysisConfig(min_history_days_for_recurrence=0)

    # ReportingSnapshot cross-reference error matrix (467..535) BEFORE patching network limit
    base_rep = make_full_reporting_snapshot()

    net_snap = make_two_facility_network_snapshot()
    orig_max_obs = net_domain_mod.MAX_OBSERVATION_RECORDS
    monkeypatch.setattr(net_domain_mod, "MAX_OBSERVATION_RECORDS", 0)
    with pytest.raises(ValueError):
        NetworkAnalysisSnapshot.model_validate(net_snap.model_dump())
    monkeypatch.setattr(net_domain_mod, "MAX_OBSERVATION_RECORDS", orig_max_obs)

    base_dict = base_rep.model_dump()
    assert (
        ReportSnapshot.model_validate(base_dict).metadata.as_of_date == base_rep.metadata.as_of_date
    )

    with pytest.raises(ValidationError, match="unknown entity"):
        bad = dict(base_dict)
        bad["inventory_observations"] = [
            {**base_dict["inventory_observations"][0], "facility_id": "FAC-UNKNOWN"}
        ]
        ReportSnapshot.model_validate(bad)
    # ReportingSnapshot valid ExpiryObservation & RouteDisruption + errors on 477, 495, 501, 515
    with pytest.raises(ValidationError, match="unknown entity"):
        bad = dict(base_dict)
        bad["expiry_observations"] = [
            {
                "observation_id": "EXP-BAD",
                "facility_id": "FAC-UNKNOWN",
                "medicine_id": "MED-1",
                "batch_id": "B-1",
                "observation_date": base_rep.metadata.as_of_date,
                "observed_wastage_units": 5.0,
                "source_record_id": "SRC-EXP-1",
            }
        ]
        ReportSnapshot.model_validate(bad)
    with pytest.raises(ValidationError, match="exceeds as_of_date"):
        bad = dict(base_dict)
        d0 = dict(base_dict["supplier_deliveries"][0])
        new_actual = base_rep.metadata.as_of_date + datetime.timedelta(days=1)
        exp_dt = (
            d0["expected_date"]
            if isinstance(d0["expected_date"], datetime.date)
            else datetime.date.fromisoformat(str(d0["expected_date"]))
        )
        bad["supplier_deliveries"] = [
            {
                **d0,
                "actual_date": new_actual,
                "delay_days": max(0, (new_actual - exp_dt).days),
            }
        ]
        ReportSnapshot.model_validate(bad)
    with pytest.raises(ValidationError, match="unknown entity"):
        bad = dict(base_dict)
        bad["supplier_shares"] = [{**base_dict["supplier_shares"][0], "supplier_id": "SUP-UNKNOWN"}]
        ReportSnapshot.model_validate(bad)
    with pytest.raises(ValidationError, match="exceeds as_of_date"):
        bad = dict(base_dict)
        bad["route_disruption_observations"] = [
            {
                "observation_id": "RDO-BAD",
                "transit_link_id": base_dict["transit_links"][0]["link_id"],
                "disruption_date": base_rep.metadata.as_of_date + datetime.timedelta(days=2),
                "effective_capacity_units": 50,
                "source_record_id": "SRC-RDO-1",
            }
        ]
        ReportSnapshot.model_validate(bad)

    # Cover 674->672 in network_intelligence/domain.py: dt comparisons vs dt_fp_by_id
    dt_snap_net = make_standard_two_facility_snapshot()
    cmp_res = compare_scenarios(
        dt_snap_net,
        (
            make_scenario(dt_snap_net, scenario_id="CMP-A"),
            make_scenario(dt_snap_net, scenario_id="CMP-B"),
        ),
    )
    net_dict = net_snap.model_dump()
    net_dict["digital_twin_snapshots"] = [dt_snap_net.model_dump()]
    net_dict["digital_twin_results"] = []
    net_dict["metadata"]["as_of_date"] = dt_snap_net.metadata.as_of_date
    net_dict["metadata"]["observation_end_date"] = dt_snap_net.metadata.as_of_date
    net_dict["forecasts"] = []
    net_dict["expiry_summaries"] = []
    net_dict["supplier_deliveries"] = []
    net_dict["supplier_shares"] = []
    net_dict["inventory_observations"] = []
    net_dict["consumption_histories"] = []
    net_dict["workflow_events"] = []
    net_dict["redistribution_summaries"] = []
    net_dict["procurement_summaries"] = []
    # Test branch where sid is in dt_fp_by_id: both matching (passes) and non-matching (raises)
    dt_cmp_copy = {**cmp_res.model_dump(), "snapshot_id": dt_snap_net.metadata.snapshot_id}
    net_dict["digital_twin_comparisons"] = [dt_cmp_copy]
    assert NetworkAnalysisSnapshot.model_validate(net_dict).digital_twin_comparisons
    with pytest.raises(ValueError, match="Conflicting MultiScenarioComparisonResult"):
        bad_cmp = {**dt_cmp_copy, "snapshot_fingerprint": "tampered-cmp-fp"}
        NetworkAnalysisSnapshot.model_validate({**net_dict, "digital_twin_comparisons": [bad_cmp]})

    # Cover 198->193 in digital_twin/engine.py: last-day dispatch with null daily demand
    null_fc = dt_snap_net.forecasts[0].model_copy(update={"forecast_daily_demand": None})
    big_batch = dt_snap_net.batches[0].model_copy(update={"quantity": 10000})
    dt_no_fc = dt_snap_net.model_copy(
        update={
            "forecasts": (null_fc,) + dt_snap_net.forecasts[1:],
            "batches": (big_batch,) + dt_snap_net.batches[1:],
        }
    )
    donor_fac = dt_snap_net.forecasts[0].facility_id
    recv_fac = (
        dt_snap_net.facilities[1].facility_id
        if dt_snap_net.facilities[1].facility_id != donor_fac
        else dt_snap_net.facilities[0].facility_id
    )
    donor_batch = big_batch
    lnk = next(
        ln
        for ln in dt_snap_net.transit_links
        if ln.from_facility_id == donor_fac and ln.to_facility_id == recv_fac
    )
    scen_trf = make_scenario(
        dt_no_fc,
        scenario_id="SCN-NULL-FC-TRF",
        interventions=(
            HypotheticalTransferIntervention(
                intervention_id="IV-NULL-FC",
                from_facility_id=donor_fac,
                to_facility_id=recv_fac,
                medicine_id=donor_batch.medicine_id,
                batch_id=donor_batch.batch_id,
                link_id=lnk.link_id,
                quantity=10,
                scheduled_dispatch_date=dt_no_fc.metadata.as_of_date + datetime.timedelta(days=13),
            ),
        ),
    )
    res_trf = run_scenario_simulation(dt_no_fc, scen_trf)
    assert res_trf.scenario_metrics is not None
    # Direct unit test of 198->193 when demand_schedule lacks dates and daily demand is None
    st_null_fc = VirtualSupplyState.from_snapshot_batches(
        as_of_date=dt_no_fc.metadata.as_of_date,
        batches=dt_no_fc.batches,
        all_pairs=tuple((f.facility_id, f.medicine_id) for f in dt_no_fc.forecasts),
    )
    ok_null, reason_null = dt_engine_mod._check_donor_safety_for_intervention(
        state=st_null_fc,
        iv=HypotheticalTransferIntervention(
            intervention_id="IV-NULL-DIRECT",
            from_facility_id=donor_fac,
            to_facility_id=recv_fac,
            medicine_id=donor_batch.medicine_id,
            batch_id=donor_batch.batch_id,
            link_id=lnk.link_id,
            quantity=10,
            scheduled_dispatch_date=dt_no_fc.metadata.as_of_date,
        ),
        dispatch_date=dt_no_fc.metadata.as_of_date,
        snapshot=dt_no_fc,
        adjusted_forecasts={(donor_fac, donor_batch.medicine_id): null_fc},
        demand_schedule={},
        histories_by_pair={
            (h.facility_id, h.medicine_id): h for h in dt_no_fc.consumption_histories
        },
        overrides_by_pair={
            (o.facility_id, o.medicine_id): o for o in dt_no_fc.safety_stock_overrides
        },
        config=scen_trf.configuration,
    )
    assert (ok_null, reason_null) == (True, "FEASIBLE_EXECUTED")

    # Cover 730, 798, 801 in demo_seed_service.py
    _, eng2, factory2 = make_temp_sqlite_db()
    run_migrations(eng2)
    world_s = build_seeded_regional_world(seed=42)
    real_plan_proc = seed_mod.plan_network_procurement

    def _fake_plan_proc(inp):
        res = real_plan_proc(inp)
        sugs = list(res.suggestions)
        if len(sugs) >= 2:
            sugs[0] = sugs[0].model_copy(
                update={
                    "safety_stock": 12,
                    "final_order_quantity": 25,
                    "scenarios": sugs[0].scenarios.model_copy(
                        update={"committed_order_quantity": 10}
                    ),
                }
            )
            sugs[1] = sugs[1].model_copy(
                update={
                    "medicine_id": "MED-NO-SUPPLIER",
                    "final_order_quantity": 25,
                    "scenarios": sugs[1].scenarios.model_copy(
                        update={"committed_order_quantity": 25}
                    ),
                }
            )
        return res.model_copy(update={"suggestions": tuple(sugs)})

    real_plan_redist = seed_mod.plan_redistribution

    def _fake_plan_redist(inp):
        res = real_plan_redist(inp)
        return res.model_copy(
            update={"proposals": (), "donor_assessments": (), "receiver_assessments": ()}
        )

    monkeypatch.setattr(seed_mod, "plan_redistribution", _fake_plan_redist)
    monkeypatch.setattr(seed_mod, "plan_network_procurement", _fake_plan_proc)
    with factory2() as s2:
        sync_operational_state_and_seed_workflows(
            s2, world=world_s, settings=PlatformSettingsConfig(), seed_workflows=True
        )
        s2.commit()
    with pytest.raises((ReportingCompatibilityError, ValidationError)):
        bad = dict(base_dict)
        bad["explanations"] = [
            {
                **base_dict["explanations"][0],
                "generated_at_snapshot": base_rep.metadata.as_of_date - datetime.timedelta(days=1),
            }
        ]
        ReportSnapshot.model_validate(bad)
    with pytest.raises((ReportingCompatibilityError, ValidationError)):
        bad = dict(base_dict)
        bad["network_report"] = {
            **base_dict["network_report"],
            "as_of_date": base_rep.metadata.as_of_date - datetime.timedelta(days=1),
        }
        ReportSnapshot.model_validate(bad)
    with pytest.raises((ReportingCompatibilityError, ValidationError)):
        bad = dict(base_dict)
        res_orig = base_dict["digital_twin_results"][0]
        res_copy = {**res_orig}
        res_copy["provenance"] = {**res_orig["provenance"], "snapshot_fingerprint": "tampered-fp"}
        bad["digital_twin_results"] = [res_orig, res_copy]
        ReportSnapshot.model_validate(bad)

    # Digital twin: procurement recalculation fallback (901-902) + null daily demand
    dt_snap = make_standard_two_facility_snapshot()
    unknown_fc = dt_snap.forecasts[0].model_copy(update={"forecast_daily_demand": None})
    dt_no_fc = dt_snap.model_copy(update={"forecasts": (unknown_fc,) + dt_snap.forecasts[1:]})
    scen = make_scenario(dt_no_fc)
    res_ok = run_scenario_simulation(dt_no_fc, scen)
    assert res_ok.scenario_metrics is not None

    monkeypatch.setattr(
        dt_engine_mod,
        "plan_network_procurement",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("test")),
    )
    res_fallback = run_scenario_simulation(dt_snap, scen)
    assert res_fallback.scenario_metrics is not None

    # Conservation invariant guard check (751)
    monkeypatch.setattr(VirtualSupplyState, "usable_stock_for_pair", lambda *_a, **_k: 9999.0)
    with pytest.raises(DigitalTwinInvariantError):
        run_scenario_simulation(dt_snap, scen)
