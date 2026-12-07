import datetime
import secrets

import pytest
from app.core.security.permissions import UserRole
from app.db.migrations.runner import run_migrations
from app.engine.digital_twin.events import (
    FacilityDemandBehavior,
    FacilityDisruptionEvent,
    TransportDisruptionEvent,
)
from app.engine.network_intelligence.graph import (
    RegionalDependencyGraph,
    compute_strongly_connected_components,
)
from app.engine.reporting.domain import ReportFilter
from app.main import create_app
from app.models.user import User
from app.schemas.platform import (
    CompareScenariosRequest,
    GenerateReportRequest,
    PlatformSettingsConfig,
    RunSimulationRequest,
    UpdatePlatformSettingsRequest,
)
from app.services.auth_service import (
    provision_demo_portal_account,
    provision_demo_reviewer_account,
    verify_demo_regeneration_token,
)
from app.services.demo_seed_service import (
    build_seeded_regional_world,
    ensure_regional_state_seeded,
    sync_operational_state_and_seed_workflows,
)
from app.services.exceptions import (
    AppServiceError,
    ForbiddenError,
    ResourceNotFoundError,
    WorkflowConflictError,
    WorkflowValidationError,
)
from app.services.platform_service import (
    clear_bundle_cache,
    compare_stored_reports,
    execute_scenario_comparison,
    execute_what_if_simulation,
    generate_and_store_report,
    get_dashboard_timeseries,
    get_entity_explanation,
    get_inventory_batches,
    get_network_overview,
    get_procurement_overview,
    get_redistribution_overview,
    get_report_detail,
    get_single_forecast,
    list_generated_reports,
    load_computed_bundle,
    queue_procurement_suggestion_workflow,
    queue_transfer_proposal_workflow,
    update_platform_settings,
)
from app.services.revalidation_service import _load_regional_pair_context
from app.services.user_service import create_user, list_users, revoke_user_sessions, update_user
from fastapi.testclient import TestClient

from tests.module06_helpers import STRONG_PASS, make_temp_sqlite_db, make_test_settings


def _seeded_session_and_users():
    _, eng, factory = make_temp_sqlite_db()
    run_migrations(eng)
    settings = make_test_settings(str(eng.url))
    app = create_app(settings=settings, engine=eng)
    pw_svc = app.state.container.password_service
    with factory() as s:
        ensure_regional_state_seeded(s)
        admin = s.query(User).filter(User.role == UserRole.ADMIN.value).first()
        if admin is None:
            admin = User(
                id="USR-ADMIN-1",
                username="admin_test",
                password_hash=pw_svc.hash_password(STRONG_PASS),
                role=UserRole.ADMIN.value,
                is_active=True,
                token_version=1,
                version=1,
            )
            s.add(admin)
            s.commit()
    return TestClient(app, base_url="http://testserver"), factory, app


def test_auth_and_user_service_edge_branches() -> None:
    """Cover demo regeneration token edges, demo quota, and sandbox barriers."""
    _, factory, app = _seeded_session_and_users()
    pw_svc = app.state.container.password_service

    assert verify_demo_regeneration_token(secret="sec", token="malformed") is None

    with factory() as s:
        # Invalid regen token rejected
        with pytest.raises(ForbiddenError):
            provision_demo_portal_account(
                s,
                role=UserRole.DEMO_VIEWER,
                password_service=pw_svc,
                ttl_minutes=30,
                max_active_accounts=5,
                request_id="REQ-BADTOK",
                regen_secret="sec",
                regeneration_token="u|s|invalid",
            )
        s.rollback()

        # Compat helper & quota reached
        u1, _ = provision_demo_reviewer_account(
            s,
            password_service=pw_svc,
            ttl_minutes=30,
            max_active_accounts=5,
            request_id="REQ-COMPAT",
        )
        assert u1.role == UserRole.DEMO_REVIEWER.value

        with pytest.raises(AppServiceError) as exc_info:
            provision_demo_portal_account(
                s,
                role=UserRole.DEMO_VIEWER,
                password_service=pw_svc,
                ttl_minutes=30,
                max_active_accounts=1,
                request_id="REQ-QUOTA",
                regen_secret="sec",
                regeneration_token=None,
            )
        assert exc_info.value.code == "DEMO_QUOTA_REACHED"
        s.rollback()

        # Demo admin vs real admin user_service guards
        demo_adm, _, _, _ = provision_demo_portal_account(
            s,
            role=UserRole.DEMO_ADMIN,
            password_service=pw_svc,
            ttl_minutes=30,
            max_active_accounts=20,
            request_id="REQ-DADM",
            regen_secret="sec",
            regeneration_token=None,
        )
        real_admin = s.query(User).filter(User.role == UserRole.ADMIN.value).first()
        assert real_admin is not None
        s.commit()

        assert list_users(s, actor=demo_adm).total >= 1
        s.commit()
        with pytest.raises(ForbiddenError):
            create_user(
                s,
                actor=demo_adm,
                username="bad_real_adm",
                password=STRONG_PASS,
                role=UserRole.ADMIN,
                assigned_facility_id=None,
                password_service=pw_svc,
                request_id="REQ-SBX-CR",
            )
        with pytest.raises(ForbiddenError):
            update_user(
                s,
                actor=demo_adm,
                target_user_id=real_admin.id,
                role=UserRole.VIEWER,
                assigned_facility_id=None,
                clear_facility_assignment=False,
                expected_version=real_admin.version,
                request_id="REQ-SBX-UP",
            )
        s.rollback()
        sbx_viewer = create_user(
            s,
            actor=demo_adm,
            username="sbx_vw",
            password=STRONG_PASS,
            role=UserRole.VIEWER,
            assigned_facility_id=None,
            password_service=pw_svc,
            request_id="REQ-SBX-VW",
        )
        with pytest.raises(ForbiddenError):
            update_user(
                s,
                actor=demo_adm,
                target_user_id=sbx_viewer.id,
                role=UserRole.ADMIN,
                assigned_facility_id=None,
                clear_facility_assignment=False,
                expected_version=sbx_viewer.version,
                request_id="REQ-SBX-ESC",
            )
        s.rollback()
        with pytest.raises(ResourceNotFoundError):
            revoke_user_sessions(
                s,
                actor=real_admin,
                target_user_id="USR-NONEXISTENT",
                reason="Check 404",
                request_id="REQ-REV-404",
            )
        s.rollback()
        with pytest.raises(ForbiddenError):
            revoke_user_sessions(
                s,
                actor=demo_adm,
                target_user_id=real_admin.id,
                reason="Sandbox check",
                request_id="REQ-REV-SBX",
            )
        s.rollback()


def test_platform_service_remaining_branches() -> None:
    """Exercise remaining filter, error, cache, report, and sim paths."""
    _, factory, _ = _seeded_session_and_users()
    clear_bundle_cache()

    with factory() as s:
        admin = s.query(User).filter(User.role == UserRole.ADMIN.value).first()
        assert admin is not None
        pharm_a = User(
            id=f"USR-PA-{secrets.token_hex(4)}",
            username="pharm.a.unit@medsupply.org",
            password_hash="h",
            role=UserRole.PHARMACIST.value,
            assigned_facility_id="FAC-A",
            is_active=True,
            token_version=1,
            version=1,
        )
        s.add(pharm_a)
        s.commit()

        # Cache eviction branch when cache reaches >= 16 entries
        bundle = load_computed_bundle(s)
        from app.services import platform_service as ps

        for i in range(17):
            ps._BUNDLE_CACHE[f"dummy-{i}"] = bundle
        _ = load_computed_bundle(s)
        clear_bundle_cache()

        # Inventory status filters (expired/expiring/usable) & facility filter
        assert get_inventory_batches(s, actor=admin, status_filter="expired").total >= 0
        assert get_inventory_batches(s, actor=admin, status_filter="expiring").total >= 0
        assert (
            get_inventory_batches(
                s, actor=admin, facility_id="FAC-A", medicine_id="MED-INS", status_filter="usable"
            ).total
            >= 0
        )

        # Single forecast 404 & facility-filtered redistribution/procurement
        with pytest.raises(ResourceNotFoundError):
            get_single_forecast(s, actor=admin, facility_id="FAC-A", medicine_id="MED-NONE")
        assert (
            get_redistribution_overview(s, actor=admin, facility_id="FAC-A").as_of_date is not None
        )
        assert get_procurement_overview(s, actor=admin, facility_id="FAC-A").as_of_date is not None

        with pytest.raises(ResourceNotFoundError):
            queue_transfer_proposal_workflow(s, actor=admin, proposal_id="PROP-MISSING")
        with pytest.raises(ResourceNotFoundError):
            queue_procurement_suggestion_workflow(s, actor=admin, suggestion_id="SUG-MISSING")

        # Explanations errors
        with pytest.raises(WorkflowValidationError):
            get_entity_explanation(s, actor=admin, entity_type="STOCKOUT", entity_id="NOSEP")
        with pytest.raises(ResourceNotFoundError):
            get_entity_explanation(s, actor=admin, entity_type="STOCKOUT", entity_id="FAC-A:NONE")
        with pytest.raises(ResourceNotFoundError):
            get_entity_explanation(s, actor=admin, entity_type="EXPIRY", entity_id="B-MISSING")
        with pytest.raises(ResourceNotFoundError):
            get_entity_explanation(s, actor=admin, entity_type="REDISTRIBUTION", entity_id="P-NONE")
        with pytest.raises(ResourceNotFoundError):
            get_entity_explanation(s, actor=admin, entity_type="PROCUREMENT", entity_id="S-NONE")
        with pytest.raises(WorkflowValidationError):
            get_entity_explanation(s, actor=admin, entity_type="UNKNOWN_KIND", entity_id="X")

        # Simulations: TransportDisruptionEvent, empty-target, invalid, and idempotent save
        sim_req = RunSimulationRequest(
            scenario_id="SCEN-UNIT-EMPTY",
            scenario_name="Empty Baseline",
            description="Verify non-facility transport event & idempotency",
            simulation_horizon_days=7,
            events=(
                TransportDisruptionEvent(
                    event_id="TD-1",
                    transit_link_id=bundle.world.transit_links[0].link_id,
                    start_date=bundle.world.as_of_date,
                    end_date=bundle.world.as_of_date + datetime.timedelta(days=2),
                    capacity_multiplier=0.5,
                ),
            ),
            interventions=(),
        )
        res1 = execute_what_if_simulation(s, actor=admin, req=sim_req)
        res2 = execute_what_if_simulation(s, actor=admin, req=sim_req)
        assert res1.provenance.run_id == res2.provenance.run_id

        with pytest.raises(WorkflowValidationError):
            execute_what_if_simulation(
                s,
                actor=admin,
                req=RunSimulationRequest(
                    scenario_id="SCEN-BAD-EVT",
                    scenario_name="Bad Facility",
                    description="Verify unknown facility raises DigitalTwinValidationError",
                    simulation_horizon_days=7,
                    events=(
                        FacilityDisruptionEvent(
                            event_id="FC-BAD",
                            facility_id="FAC-DOES-NOT-EXIST",
                            start_date=bundle.world.as_of_date,
                            end_date=bundle.world.as_of_date + datetime.timedelta(days=1),
                            can_receive_shipments=False,
                            can_dispatch_shipments=False,
                            dispensing_available=True,
                            demand_behavior=FacilityDemandBehavior.SUPPRESS,
                        ),
                    ),
                ),
            )

        with pytest.raises(WorkflowValidationError):
            execute_scenario_comparison(
                s,
                actor=admin,
                req=CompareScenariosRequest(
                    scenarios=(
                        RunSimulationRequest(
                            scenario_id="DUP",
                            scenario_name="Scenario A",
                            description="First copy",
                            simulation_horizon_days=7,
                        ),
                        RunSimulationRequest(
                            scenario_id="DUP",
                            scenario_name="Scenario B",
                            description="Duplicate scenario_id",
                            simulation_horizon_days=7,
                        ),
                    )
                ),
            )

        # Network overview scoped as Pharmacist
        net = get_network_overview(s, actor=pharm_a)
        assert all(n.node_id == "FAC-A" for n in net.nodes)

        # Reports scoped as admin vs pharmacist + error paths
        rep_adm = generate_and_store_report(
            s, actor=admin, req=GenerateReportRequest(title="Admin Full")
        )
        rep_ph = generate_and_store_report(
            s,
            actor=pharm_a,
            req=GenerateReportRequest(title="Fac A Only", facility_ids=("FAC-A",)),
        )
        assert list_generated_reports(s, actor=pharm_a).total >= 1
        with pytest.raises(ForbiddenError):
            generate_and_store_report(
                s,
                actor=pharm_a,
                req=GenerateReportRequest(title="Forbidden", facility_ids=("FAC-B",)),
            )
        with pytest.raises(ResourceNotFoundError):
            get_report_detail(s, actor=admin, report_id="REP-NOPE")
        with pytest.raises(ForbiddenError):
            get_report_detail(s, actor=pharm_a, report_id=rep_adm.report_id)

        from app.models.regional_platform import GeneratedReportRecord

        ph_row = s.get(GeneratedReportRecord, rep_ph.report_id)
        assert ph_row is not None
        ph_row.report_json = ph_row.report_json.replace(
            '"contract_version":"1.0.0"', '"contract_version":"9.9.9"'
        )
        s.commit()
        with pytest.raises(WorkflowValidationError):
            compare_stored_reports(
                s,
                actor=admin,
                previous_report_id=rep_adm.report_id,
                current_report_id=rep_ph.report_id,
            )
        s.rollback()

        # Settings version conflict
        with pytest.raises(WorkflowConflictError):
            update_platform_settings(
                s,
                admin_user=admin,
                payload=UpdatePlatformSettingsRequest(
                    settings=PlatformSettingsConfig(),
                    expected_version=99999,
                    reason="Stale test",
                ),
                request_id="REQ-SET-CONF",
            )
        s.rollback()

        # Timeseries error paths
        with pytest.raises(ResourceNotFoundError):
            get_dashboard_timeseries(s, actor=admin, medicine_id="MED-NOPE")
        with pytest.raises(WorkflowValidationError):
            get_dashboard_timeseries(
                s,
                actor=admin,
                range_key="CUSTOM",
                start_date=datetime.date(2026, 6, 10),
                end_date=datetime.date(2026, 6, 1),
            )

        # Revalidation helper negative checks
        assert (
            _load_regional_pair_context(
                s,
                facility_id="FAC-NONEXIST",
                medicine_id="MED-INS",
                as_of_date=bundle.world.as_of_date,
                expected_daily_demand=5.0,
                inv_batches=(),
                horizon_days=7,
            )
            is None
        )
        # Re-sync without workflows
        world = build_seeded_regional_world(seed=42)
        assert (
            sync_operational_state_and_seed_workflows(
                s, world=world, settings=PlatformSettingsConfig(), seed_workflows=False
            )
            == 0
        )


def test_engine_small_edge_guards() -> None:
    """Cover remaining 1-2 line defensive guards in graph, reporting filter, and digital twin."""
    empty_graph = RegionalDependencyGraph(
        facility_ids=(),
        medicine_ids=(),
        supplier_ids=(),
        links_by_id={},
        adj={},
        nodes=(),
        edges=(),
    )
    assert compute_strongly_connected_components(empty_graph) == 0

    rf = ReportFilter(
        reporting_period_start=datetime.date(2026, 1, 1),
        reporting_period_end=datetime.date(2026, 1, 10),
        as_of_date=datetime.date(2026, 1, 10),
    )
    assert rf.as_of_date == datetime.date(2026, 1, 10)
