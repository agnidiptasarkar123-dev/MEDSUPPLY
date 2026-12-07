import datetime
import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security.permissions import (
    FacilityAccessError,
    UserRole,
    enforce_facility_access,
    is_pharmacist_role,
    is_viewer_role,
)
from app.core.time_utils import DEFAULT_DISPLAY_TIMEZONE, current_utc_timestamp
from app.db.migrations.runner import begin_immediate
from app.engine.decision_intelligence import (
    DecisionExplanation,
    ExpiryExplanationInput,
    ExplanationContext,
    ExplanationDepth,
    NetworkExplanationInput,
    ProcurementExplanationInput,
    RedistributionExplanationInput,
    StockoutExplanationInput,
    explain_batch_expiry,
    explain_network,
    explain_procurement_suggestion,
    explain_stockout,
    explain_transfer_proposal,
)
from app.engine.digital_twin.domain import (
    DigitalTwinSimulationResult,
    MultiScenarioComparisonResult,
)
from app.engine.digital_twin.scenario import ScenarioDefinition, SimulationConfiguration
from app.engine.digital_twin.service import (
    compare_scenarios,
    create_digital_twin_snapshot,
    run_baseline_simulation,
    run_scenario_simulation,
)
from app.engine.digital_twin.snapshot import DigitalTwinSnapshot, WorkflowStateSnapshot
from app.engine.digital_twin.validation import DigitalTwinValidationError
from app.engine.expiry.domain import (
    BatchExpiryResult,
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryRiskTier,
    FacilityMedicineExpirySummary,
)
from app.engine.expiry.service import analyze_expiry_batch, detect_expiring_batches_across_summaries
from app.engine.forecasting.domain import (
    ForecastInput,
    ForecastResponse,
    InventoryBatch,
    RiskTier,
)
from app.engine.forecasting.service import forecast_facility_medicine
from app.engine.network_intelligence.constants import FindingSeverity
from app.engine.network_intelligence.domain import (
    NetworkAnalysisSnapshot,
    NetworkIntelligenceReport,
    NetworkSnapshotMetadata,
    SanitisedWorkflowEvent,
)
from app.engine.network_intelligence.service import analyze_network_bottlenecks
from app.engine.procurement.domain import (
    InboundShipment,
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    ProcurementNetworkSummary,
    SupplierOption,
)
from app.engine.procurement.service import (
    extract_proposals_for_facility_medicine,
    plan_network_procurement,
)
from app.engine.redistribution.domain import (
    RedistributionConfig,
    RedistributionInput,
    RedistributionSummary,
)
from app.engine.redistribution.service import plan_redistribution
from app.engine.reporting import (
    create_report_snapshot,
    export_report_csv,
    export_report_json,
    export_report_pdf,
    generate_operational_report,
    read_sanitised_governance_from_db,
    resolve_authorised_scope,
    validate_filter_against_scope,
)
from app.engine.reporting.comparisons import compare_reports
from app.engine.reporting.constants import (
    CsvTableType,
    ReportCategory,
)
from app.engine.reporting.domain import (
    AuthorisedReportScope,
    PaginationSpec,
    RegionalOperationalReport,
    ReportConfig,
    ReportFilter,
)
from app.engine.reporting.export.pdf_export import detect_pdf_capability
from app.engine.reporting.validation import ReportingAuthorizationError, ReportingCompatibilityError
from app.models.audit_log import AuditLogEntry
from app.models.regional_platform import (
    GeneratedReportRecord,
    RegionalStateRecord,
    SimulationRunRecord,
)
from app.models.user import User
from app.models.workflow import (
    InventoryReservation,
    ProcurementWorkflowStatus,
    TransferWorkflowStatus,
    WorkflowRecord,
)
from app.schemas.audit import AuditAction
from app.schemas.platform import (
    CompareScenariosRequest,
    DashboardSummaryResponse,
    DashboardTimeSeriesPoint,
    DashboardTimeSeriesResponse,
    ExpiryOverviewResponse,
    FacilityMedicineStatusRow,
    GeneratedReportDetailResponse,
    GenerateReportRequest,
    GraphEdgeView,
    GraphNodeView,
    InventoryBatchView,
    MonthlyNavBucket,
    NetworkOverviewResponse,
    PaginatedForecastsResponse,
    PaginatedInventoryBatchesResponse,
    PaginatedReportSummariesResponse,
    PaginatedSimulationRunsResponse,
    PlatformSettingsConfig,
    PlatformSettingsView,
    ProcurementOverviewResponse,
    RedistributionOverviewResponse,
    RegionalWorldData,
    ReportCompareResponse,
    ReportCsvExportResponse,
    ReportPdfCapabilityResponse,
    ReportSummaryListItem,
    RunSimulationRequest,
    SimulationBaselineResponse,
    SimulationRunSummaryItem,
    UpdatePlatformSettingsRequest,
    coerce_json_dates,
)
from app.schemas.workflow import WorkflowRecordView
from app.services.audit_service import append_audit_event
from app.services.demo_seed_service import (
    ensure_regional_state_seeded,
    sync_operational_state_and_seed_workflows,
)
from app.services.exceptions import (
    ForbiddenError,
    ResourceNotFoundError,
    WorkflowConflictError,
    WorkflowValidationError,
)
from app.services.workflow_service import (
    register_procurement_suggestion_workflow,
    register_transfer_proposal_workflow,
)


@dataclass(frozen=True, slots=True)
class ComputedNetworkBundle:
    """Authoritative computed bundle across Modules 01-08 for current persisted regional state."""

    cache_key: str
    state_version: int
    snapshot_updated_at: datetime.datetime
    world: RegionalWorldData
    settings: PlatformSettingsConfig
    forecasts: tuple[ForecastResponse, ...]
    forecast_by_pair: dict[tuple[str, str], ForecastResponse]
    expiry_summaries: tuple[FacilityMedicineExpirySummary, ...]
    expiry_by_pair: dict[tuple[str, str], FacilityMedicineExpirySummary]
    redistribution: RedistributionSummary
    procurement: ProcurementNetworkSummary
    network_explanation: DecisionExplanation
    network_report: NetworkIntelligenceReport
    digital_twin_snapshot: DigitalTwinSnapshot
    baseline_simulation: DigitalTwinSimulationResult
    reserved_by_batch: dict[str, int]
    reserved_by_pair: dict[tuple[str, str], int]
    pending_workflows_count: int


_BUNDLE_CACHE: dict[str, ComputedNetworkBundle] = {}
_MAX_CACHE_ENTRIES = 16


def clear_bundle_cache() -> None:
    """Clear in-process orchestration cache cleanly (used by resets/tests)."""
    _BUNDLE_CACHE.clear()


def _enforce_actor_facilities(actor: User, target_facility_ids: tuple[str, ...]) -> None:
    role_enum = UserRole(actor.role)
    if not target_facility_ids:
        return
    try:
        enforce_facility_access(
            role=role_enum,
            assigned_facility_id=actor.assigned_facility_id,
            target_facility_ids=target_facility_ids,
        )
    except FacilityAccessError as exc:
        raise ForbiddenError(code="FACILITY_ACCESS_DENIED", message=str(exc)) from exc


def _allowed_facility_ids_for_actor(actor: User, world: RegionalWorldData) -> set[str]:
    role_enum = UserRole(actor.role)
    if is_pharmacist_role(role_enum) or (
        is_viewer_role(role_enum) and actor.assigned_facility_id is not None
    ):
        return {actor.assigned_facility_id} if actor.assigned_facility_id else set()
    return {f.facility_id for f in world.facilities}


def _paginate_tuple[T](
    items: tuple[T, ...], page: int, page_size: int
) -> tuple[tuple[T, ...], int]:
    total = len(items)
    start = (page - 1) * page_size
    return items[start : start + page_size], total


def _build_cache_key(
    session: Session,
    state: RegionalStateRecord,
) -> tuple[str, dict[str, int], dict[tuple[str, str], int], int, tuple[WorkflowRecord, ...]]:
    res_rows = session.scalars(
        select(InventoryReservation).where(InventoryReservation.status == "ACTIVE")
    ).all()
    reserved_by_batch: dict[str, int] = {}
    reserved_by_pair: dict[tuple[str, str], int] = {}
    for row in res_rows:
        reserved_by_batch[row.batch_id] = (
            reserved_by_batch.get(row.batch_id, 0) + row.reserved_quantity
        )
        pair = (row.facility_id, row.medicine_id)
        reserved_by_pair[pair] = reserved_by_pair.get(pair, 0) + row.reserved_quantity

    wf_rows = tuple(
        session.scalars(select(WorkflowRecord).order_by(WorkflowRecord.workflow_id)).all()
    )
    pending_count = sum(
        1
        for w in wf_rows
        if w.current_status
        in (
            TransferWorkflowStatus.PROPOSED.value,
            TransferWorkflowStatus.APPROVED.value,
            TransferWorkflowStatus.IN_TRANSIT.value,
            TransferWorkflowStatus.REQUIRES_REVIEW.value,
            ProcurementWorkflowStatus.PENDING.value,
            ProcurementWorkflowStatus.SIMULATED_ORDERED.value,
        )
    )
    max_seq = int(session.scalar(select(func.max(AuditLogEntry.sequence_number))) or 0)
    wf_sig = "|".join(f"{w.workflow_id}:{w.current_status}:{w.version}" for w in wf_rows)
    res_sig = "|".join(f"{k}:{v}" for k, v in sorted(reserved_by_batch.items()))
    raw = f"v{state.version}:{state.seed}:{max_seq}:{wf_sig}:{res_sig}:{hash(state.settings_json)}"
    key = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return key, reserved_by_batch, reserved_by_pair, pending_count, wf_rows


def load_computed_bundle(session: Session) -> ComputedNetworkBundle:
    """Load RegionalStateRecord and deterministically compute or return cached M01-M08 bundle."""
    state = ensure_regional_state_seeded(session)
    cache_key, reserved_by_batch, reserved_by_pair, pending_count, wf_rows = _build_cache_key(
        session, state
    )
    cached = _BUNDLE_CACHE.get(cache_key)
    if cached is not None:
        return cached

    world = RegionalWorldData.model_validate(coerce_json_dates(json.loads(state.snapshot_json)))
    settings = PlatformSettingsConfig.model_validate_json(state.settings_json)
    as_of = world.as_of_date

    fac_map = {f.facility_id: f for f in world.facilities}
    med_map = {m.medicine_id: m for m in world.medicines}
    hist_by_pair = {(h.facility_id, h.medicine_id): h.records for h in world.consumption_histories}
    batches_by_pair: dict[tuple[str, str], list[ExpiryBatch]] = {}
    for b in world.batches:
        batches_by_pair.setdefault((b.facility_id, b.medicine_id), []).append(b)

    horizon_days = max(settings.forecast_horizon_days, settings.expiry_window_days + 1)
    forecasts: list[ForecastResponse] = []
    forecast_by_pair: dict[tuple[str, str], ForecastResponse] = {}
    for fid, fac in sorted(fac_map.items()):
        for mid, med in sorted(med_map.items()):
            pair_batches = tuple(batches_by_pair.get((fid, mid), ()))
            inv_batches = tuple(
                InventoryBatch(
                    batch_id=b.batch_id,
                    quantity=b.quantity,
                    expiry_date=b.expiry_date,
                )
                for b in pair_batches
            )
            fc = forecast_facility_medicine(
                ForecastInput(
                    facility=fac,
                    medicine=med,
                    as_of_date=as_of,
                    inventory_batches=inv_batches,
                    consumption_history=hist_by_pair.get((fid, mid), ()),
                    forecast_horizon_days=horizon_days,
                    alpha=settings.smoothing_alpha,
                )
            )
            forecasts.append(fc)
            forecast_by_pair[(fid, mid)] = fc

    expiry_cfg = ExpiryConfig(expiry_window_days=settings.expiry_window_days)
    expiry_inputs = tuple(
        ExpiryInput(
            facility=fac_map[fc.facility_id],
            medicine=med_map[fc.medicine_id],
            batches=tuple(batches_by_pair.get((fc.facility_id, fc.medicine_id), ())),
            forecast=fc,
            config=expiry_cfg,
        )
        for fc in forecasts
    )
    expiry_summaries = analyze_expiry_batch(expiry_inputs)
    expiry_by_pair = {(e.facility_id, e.medicine_id): e for e in expiry_summaries}

    redist_cfg = RedistributionConfig(
        target_cover_days=settings.target_cover_days,
        donor_protection_horizon_days=settings.donor_protection_horizon_days,
        safety_stock_z_score=settings.safety_stock_z_score,
    )
    redist_summary = plan_redistribution(
        RedistributionInput(
            as_of_date=as_of,
            facilities=world.facilities,
            medicines=world.medicines,
            batches=world.batches,
            forecasts=tuple(forecasts),
            expiry_summaries=expiry_summaries,
            consumption_histories=world.consumption_histories,
            transit_links=world.transit_links,
            safety_stock_overrides=world.safety_stock_overrides,
            config=redist_cfg,
        )
    )

    sup_by_med: dict[str, list[SupplierOption]] = {}
    for sup in world.suppliers:
        sup_by_med.setdefault(sup.medicine_id, []).append(sup)
    inb_by_pair: dict[tuple[str, str], list[InboundShipment]] = {}
    for inb in world.inbound_shipments:
        inb_by_pair.setdefault((inb.facility_id, inb.medicine_id), []).append(inb)

    proc_cfg = ProcurementConfig(
        target_cover_days=settings.procurement_target_cover_days,
        default_z_score=settings.safety_stock_z_score,
    )
    proc_items: list[ProcurementFacilityMedicineInput] = []
    for fc in forecasts:
        med_sups = tuple(sup_by_med.get(fc.medicine_id, ()))
        if not med_sups:
            continue
        trf_props = extract_proposals_for_facility_medicine(
            redistribution_summary=redist_summary,
            facility_id=fc.facility_id,
            medicine_id=fc.medicine_id,
        )
        proc_items.append(
            ProcurementFacilityMedicineInput(
                facility=fac_map[fc.facility_id],
                medicine=med_map[fc.medicine_id],
                forecast=fc,
                batches=tuple(batches_by_pair.get((fc.facility_id, fc.medicine_id), ())),
                historical_records=hist_by_pair.get((fc.facility_id, fc.medicine_id), ()),
                suppliers=med_sups,
                inbound_shipments=tuple(inb_by_pair.get((fc.facility_id, fc.medicine_id), ())),
                transfer_proposals=trf_props,
                config=proc_cfg,
            )
        )
    proc_summary = plan_network_procurement(
        ProcurementNetworkInput(as_of_date=as_of, items=tuple(proc_items))
    )

    net_explanation = explain_network(
        NetworkExplanationInput(
            snapshot_date=as_of,
            redistribution_summary=redist_summary,
            procurement_summary=proc_summary,
            forecasts=tuple(forecasts),
            expiry_summaries=expiry_summaries,
            context=ExplanationContext(depth=ExplanationDepth.DETAILED),
        )
    )

    active_dt_statuses = (
        "PROPOSED",
        "PENDING",
        "APPROVED",
        "IN_TRANSIT",
        "SIMULATED_ORDERED",
    )
    wf_snapshots = tuple(
        WorkflowStateSnapshot(
            workflow_id=w.workflow_id,
            recommendation_type=(
                "TRANSFER" if w.recommendation_type == "TRANSFER" else "PROCUREMENT"
            ),
            facility_id=w.facility_id,
            to_facility_id=w.to_facility_id,
            medicine_id=w.medicine_id,
            batch_id=w.batch_id,
            quantity=w.original_quantity,
            status=(
                "PROPOSED"
                if w.current_status == "PROPOSED"
                else "PENDING"
                if w.current_status == "PENDING"
                else "APPROVED"
                if w.current_status == "APPROVED"
                else "IN_TRANSIT"
                if w.current_status == "IN_TRANSIT"
                else "SIMULATED_ORDERED"
            ),
        )
        for w in wf_rows
        if w.current_status in active_dt_statuses
    )
    dt_snapshot = create_digital_twin_snapshot(
        snapshot_id=f"DT-REGIONAL-{cache_key[:10]}",
        as_of_date=as_of,
        source_version=f"v{state.version}",
        simulator_seed=world.seed,
        facilities=world.facilities,
        medicines=world.medicines,
        batches=world.batches,
        forecasts=tuple(forecasts),
        consumption_histories=world.consumption_histories,
        expiry_summaries=expiry_summaries,
        transit_links=world.transit_links,
        suppliers=world.suppliers,
        inbound_shipments=world.inbound_shipments,
        transfer_proposals=redist_summary.proposals,
        workflow_states=wf_snapshots,
        safety_stock_overrides=world.safety_stock_overrides,
    )
    dt_cfg = SimulationConfiguration(
        redistribution_config=redist_cfg,
        procurement_config=proc_cfg,
    )
    baseline_sim = run_baseline_simulation(
        dt_snapshot,
        simulation_horizon_days=settings.default_simulation_horizon_days,
        configuration=dt_cfg,
    )

    sanitised_wf_events = tuple(
        SanitisedWorkflowEvent(
            event_id=f"EV-{w.workflow_id}",
            workflow_id=w.workflow_id,
            recommendation_type="TRANSFER"
            if w.recommendation_type == "TRANSFER"
            else "PROCUREMENT",
            facility_id=w.facility_id,
            to_facility_id=w.to_facility_id,
            medicine_id=w.medicine_id,
            action=f"WORKFLOW_{w.current_status}",
            previous_status=None,
            new_status=w.current_status,
            rejection_category=None,
            event_date=min(as_of, w.updated_at.date()),
        )
        for w in wf_rows
    )
    obs_start = as_of - datetime.timedelta(days=89)
    net_snap = NetworkAnalysisSnapshot(
        metadata=NetworkSnapshotMetadata(
            snapshot_id=f"NET-{cache_key[:10]}",
            as_of_date=as_of,
            observation_start_date=obs_start,
            observation_end_date=as_of,
            source_fingerprints={
                f"digital_twin:{dt_snapshot.metadata.snapshot_id}": (
                    dt_snapshot.metadata.snapshot_fingerprint
                ),
            },
        ),
        facilities=world.facilities,
        medicines=world.medicines,
        inventory_observations=world.historical_inventory_observations,
        consumption_histories=world.consumption_histories,
        forecasts=tuple(forecasts),
        batches=world.batches,
        expiry_summaries=expiry_summaries,
        transit_links=world.transit_links,
        redistribution_summaries=(redist_summary,),
        suppliers=world.suppliers,
        supplier_deliveries=world.supplier_deliveries,
        supplier_shares=world.supplier_shares,
        inbound_shipments=world.inbound_shipments,
        procurement_summaries=(proc_summary,),
        route_disruption_observations=world.route_disruption_observations,
        expiry_observations=world.expiry_observations,
        digital_twin_snapshots=(dt_snapshot,),
        digital_twin_results=(baseline_sim,),
        workflow_events=sanitised_wf_events,
    )
    net_report = analyze_network_bottlenecks(net_snap)

    bundle = ComputedNetworkBundle(
        cache_key=cache_key,
        state_version=state.version,
        snapshot_updated_at=state.updated_at,
        world=world,
        settings=settings,
        forecasts=tuple(forecasts),
        forecast_by_pair=forecast_by_pair,
        expiry_summaries=expiry_summaries,
        expiry_by_pair=expiry_by_pair,
        redistribution=redist_summary,
        procurement=proc_summary,
        network_explanation=net_explanation,
        network_report=net_report,
        digital_twin_snapshot=dt_snapshot,
        baseline_simulation=baseline_sim,
        reserved_by_batch=reserved_by_batch,
        reserved_by_pair=reserved_by_pair,
        pending_workflows_count=pending_count,
    )
    if len(_BUNDLE_CACHE) >= _MAX_CACHE_ENTRIES:
        _BUNDLE_CACHE.clear()
    _BUNDLE_CACHE[cache_key] = bundle
    return bundle


def get_dashboard_summary(
    session: Session, *, actor: User, display_timezone: str = DEFAULT_DISPLAY_TIMEZONE
) -> DashboardSummaryResponse:
    """Compute regional command center summary scoped by actor role and facility."""
    bundle = load_computed_bundle(session)
    allowed_facs = _allowed_facility_ids_for_actor(actor, bundle.world)
    fac_map = {f.facility_id: f for f in bundle.world.facilities}
    med_map = {m.medicine_id: m for m in bundle.world.medicines}

    scoped_forecasts = tuple(fc for fc in bundle.forecasts if fc.facility_id in allowed_facs)
    scoped_expiry = tuple(ex for ex in bundle.expiry_summaries if ex.facility_id in allowed_facs)

    status_rows: list[FacilityMedicineStatusRow] = []
    for fc in scoped_forecasts:
        ex = bundle.expiry_by_pair[(fc.facility_id, fc.medicine_id)]
        status_rows.append(
            FacilityMedicineStatusRow(
                facility_id=fc.facility_id,
                facility_name=fac_map[fc.facility_id].facility_name,
                medicine_id=fc.medicine_id,
                medicine_name=med_map[fc.medicine_id].medicine_name,
                unit=fc.unit,
                usable_stock=fc.usable_stock,
                expired_stock=fc.expired_stock,
                forecast_daily_demand=fc.forecast_daily_demand,
                days_of_cover=fc.days_of_cover,
                stockout_risk_tier=fc.risk_tier,
                expiry_risk_tier=ex.overall_expiry_status,
                projected_wastage_units=ex.total_projected_wastage,
                reserved_outbound_units=bundle.reserved_by_pair.get(
                    (fc.facility_id, fc.medicine_id), 0
                ),
            )
        )

    expiring_alerts = detect_expiring_batches_across_summaries(
        scoped_expiry, expiry_window_days=bundle.settings.expiry_window_days
    )
    scoped_proposals = tuple(
        p
        for p in bundle.redistribution.proposals
        if p.from_facility_id in allowed_facs or p.to_facility_id in allowed_facs
    )
    scoped_suggestions = tuple(
        s for s in bundle.procurement.suggestions if s.facility_id in allowed_facs
    )
    scoped_findings = tuple(
        f
        for f in bundle.network_report.findings
        if not f.affected_facility_ids
        or any(fid in allowed_facs for fid in f.affected_facility_ids)
    )

    _, _, _, audit_verif = read_sanitised_governance_from_db(
        session,
        actor=actor,
        verify_chain=False,
    )

    total_wastage = round(
        sum(
            ex.total_projected_wastage
            for ex in scoped_expiry
            if ex.total_projected_wastage is not None
        ),
        2,
    )
    return DashboardSummaryResponse(
        as_of_date=bundle.world.as_of_date,
        server_time_utc=current_utc_timestamp(),
        snapshot_generated_at_utc=bundle.snapshot_updated_at,
        display_timezone=display_timezone,
        is_simulated_data=True,
        simulator_seed=bundle.world.seed,
        facilities_count=len(allowed_facs),
        medicines_count=len(bundle.world.medicines),
        total_usable_units=sum(fc.usable_stock for fc in scoped_forecasts),
        total_expired_units=sum(fc.expired_stock for fc in scoped_forecasts),
        critical_stockout_pairs=sum(
            1 for fc in scoped_forecasts if fc.risk_tier == RiskTier.CRITICAL
        ),
        high_stockout_pairs=sum(1 for fc in scoped_forecasts if fc.risk_tier == RiskTier.HIGH),
        expiring_batches_count=len(expiring_alerts),
        projected_wastage_units=total_wastage,
        transfer_proposals_count=len(scoped_proposals),
        procurement_orders_recommended=sum(
            1
            for s in scoped_suggestions
            if s.final_order_quantity is not None and s.final_order_quantity > 0
        ),
        pending_workflow_approvals=bundle.pending_workflows_count,
        critical_bottlenecks_count=sum(
            1 for f in scoped_findings if f.severity == FindingSeverity.CRITICAL
        ),
        high_bottlenecks_count=sum(
            1 for f in scoped_findings if f.severity == FindingSeverity.HIGH
        ),
        audit_verification_state=audit_verif.verification_state,
        status_matrix=tuple(status_rows),
        top_transfer_proposals=scoped_proposals[:5],
        top_procurement_suggestions=scoped_suggestions[:5],
        top_bottlenecks=scoped_findings[:5],
        network_explanation=bundle.network_explanation,
    )


def get_inventory_batches(
    session: Session,
    *,
    actor: User,
    facility_id: str | None = None,
    medicine_id: str | None = None,
    status_filter: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> PaginatedInventoryBatchesResponse:
    """List paginated batches across authorised facilities with FEFO & reservation status."""
    if facility_id:
        _enforce_actor_facilities(actor, (facility_id,))
    bundle = load_computed_bundle(session)
    allowed = _allowed_facility_ids_for_actor(actor, bundle.world)
    fac_map = {f.facility_id: f for f in bundle.world.facilities}
    med_map = {m.medicine_id: m for m in bundle.world.medicines}
    as_of = bundle.world.as_of_date

    batch_result_map: dict[str, BatchExpiryResult] = {}
    for summary in bundle.expiry_summaries:
        for br in summary.batch_results:
            batch_result_map[br.batch_id] = br

    views: list[InventoryBatchView] = []
    for b in sorted(bundle.world.batches, key=lambda x: (x.expiry_date, x.batch_id)):
        if b.facility_id not in allowed:
            continue
        if facility_id and b.facility_id != facility_id:
            continue
        if medicine_id and b.medicine_id != medicine_id:
            continue
        days_until = (b.expiry_date - as_of).days
        is_exp = days_until < 0
        within_win = 0 <= days_until <= bundle.settings.expiry_window_days
        if status_filter == "expired" and not is_exp:
            continue
        if status_filter == "expiring" and not within_win:
            continue
        if status_filter == "usable" and is_exp:
            continue
        reserved_q = bundle.reserved_by_batch.get(b.batch_id, 0)
        avail_q = 0 if is_exp else max(0, b.quantity - reserved_q)
        br_item = batch_result_map.get(b.batch_id)
        views.append(
            InventoryBatchView(
                batch_id=b.batch_id,
                facility_id=b.facility_id,
                facility_name=fac_map[b.facility_id].facility_name,
                medicine_id=b.medicine_id,
                medicine_name=med_map[b.medicine_id].medicine_name,
                unit=med_map[b.medicine_id].unit,
                quantity=b.quantity,
                reserved_quantity=reserved_q,
                available_quantity=avail_q,
                expiry_date=b.expiry_date,
                days_until_expiry=days_until,
                is_expired=is_exp,
                within_expiry_window=within_win,
                projected_wastage_units=(
                    br_item.projected_wastage if br_item is not None else None
                ),
            )
        )

    paged_items, total = _paginate_tuple(tuple(views), page, page_size)
    return PaginatedInventoryBatchesResponse(
        items=paged_items,
        facilities=tuple(f for f in bundle.world.facilities if f.facility_id in allowed),
        medicines=bundle.world.medicines,
        as_of_date=as_of,
        total_usable_units=sum(v.quantity for v in views if not v.is_expired),
        total_expired_units=sum(v.quantity for v in views if v.is_expired),
        total_reserved_units=sum(v.reserved_quantity for v in views),
        total=total,
        page=page,
        page_size=page_size,
    )


def list_forecasts(
    session: Session,
    *,
    actor: User,
    facility_id: str | None = None,
    medicine_id: str | None = None,
    risk_tier: RiskTier | None = None,
    page: int = 1,
    page_size: int = 50,
) -> PaginatedForecastsResponse:
    """List Module 01 stockout forecasts enforcing facility access boundaries."""
    if facility_id:
        _enforce_actor_facilities(actor, (facility_id,))
    bundle = load_computed_bundle(session)
    allowed = _allowed_facility_ids_for_actor(actor, bundle.world)

    filtered = tuple(
        fc
        for fc in bundle.forecasts
        if fc.facility_id in allowed
        and (facility_id is None or fc.facility_id == facility_id)
        and (medicine_id is None or fc.medicine_id == medicine_id)
        and (risk_tier is None or fc.risk_tier == risk_tier)
    )
    paged, total = _paginate_tuple(filtered, page, page_size)
    return PaginatedForecastsResponse(
        items=paged,
        as_of_date=bundle.world.as_of_date,
        total=total,
        page=page,
        page_size=page_size,
    )


def get_single_forecast(
    session: Session,
    *,
    actor: User,
    facility_id: str,
    medicine_id: str,
) -> ForecastResponse:
    """Retrieve single facility-medicine forecast enforcing facility scoping."""
    _enforce_actor_facilities(actor, (facility_id,))
    bundle = load_computed_bundle(session)
    fc = bundle.forecast_by_pair.get((facility_id, medicine_id))
    if fc is None:
        raise ResourceNotFoundError(
            code="FORECAST_NOT_FOUND",
            message=f"Forecast not found for {facility_id}/{medicine_id}.",
        )
    return fc


def get_expiry_overview(
    session: Session,
    *,
    actor: User,
    facility_id: str | None = None,
    medicine_id: str | None = None,
    risk_tier: ExpiryRiskTier | None = None,
) -> ExpiryOverviewResponse:
    """Retrieve Module 02 FEFO expiry summaries and batch alerts scoped by actor."""
    if facility_id:
        _enforce_actor_facilities(actor, (facility_id,))
    bundle = load_computed_bundle(session)
    allowed = _allowed_facility_ids_for_actor(actor, bundle.world)

    summaries = tuple(
        ex
        for ex in bundle.expiry_summaries
        if ex.facility_id in allowed
        and (facility_id is None or ex.facility_id == facility_id)
        and (medicine_id is None or ex.medicine_id == medicine_id)
        and (risk_tier is None or ex.overall_expiry_status == risk_tier)
    )
    alerts = detect_expiring_batches_across_summaries(
        summaries, expiry_window_days=bundle.settings.expiry_window_days
    )
    total_w = round(
        sum(s.total_projected_wastage for s in summaries if s.total_projected_wastage is not None),
        2,
    )
    return ExpiryOverviewResponse(
        as_of_date=bundle.world.as_of_date,
        expiry_window_days=bundle.settings.expiry_window_days,
        total_projected_wastage_units=total_w,
        total_at_risk_batches=len(alerts),
        summaries=summaries,
        alerts=alerts,
    )


def get_redistribution_overview(
    session: Session,
    *,
    actor: User,
    facility_id: str | None = None,
    medicine_id: str | None = None,
) -> RedistributionOverviewResponse:
    """Retrieve Module 03 transfer optimization proposals & rejected paths scoped by actor."""
    if facility_id:
        _enforce_actor_facilities(actor, (facility_id,))
    bundle = load_computed_bundle(session)
    allowed = _allowed_facility_ids_for_actor(actor, bundle.world)

    props = tuple(
        p
        for p in bundle.redistribution.proposals
        if (p.from_facility_id in allowed or p.to_facility_id in allowed)
        and (
            facility_id is None
            or p.from_facility_id == facility_id
            or p.to_facility_id == facility_id
        )
        and (medicine_id is None or p.medicine_id == medicine_id)
    )
    rejs = tuple(
        r
        for r in bundle.redistribution.rejected_candidates
        if (
            (r.to_facility_id in allowed if r.to_facility_id else False)
            or (r.from_facility_id in allowed if r.from_facility_id else False)
        )
        and (medicine_id is None or r.medicine_id == medicine_id)
    )
    return RedistributionOverviewResponse(
        as_of_date=bundle.world.as_of_date,
        proposals=props,
        rejected_candidates=rejs,
        transit_links=bundle.world.transit_links,
        total_transfer_units=sum(p.quantity for p in props),
        total_shortage_units_addressed=sum(min(p.quantity, p.receiver_need) for p in props),
        total_wastage_units_saved=round(sum(p.projected_wastage_avoided for p in props), 2),
        unresolved_shortage_units=bundle.redistribution.unresolved_shortage_units,
    )


def queue_transfer_proposal_workflow(
    session: Session,
    *,
    actor: User,
    proposal_id: str,
) -> WorkflowRecordView:
    """Ensure a Module 03 TransferProposal is registered inside Module 06 approval workflows."""
    bundle = load_computed_bundle(session)
    proposal = next(
        (p for p in bundle.redistribution.proposals if p.proposal_id == proposal_id), None
    )
    if proposal is None:
        raise ResourceNotFoundError(
            code="PROPOSAL_NOT_FOUND",
            message=f"Transfer proposal {proposal_id!r} was not found in current snapshot.",
        )
    _enforce_actor_facilities(actor, (proposal.from_facility_id, proposal.to_facility_id))

    existing = session.scalar(
        select(WorkflowRecord).where(WorkflowRecord.source_recommendation_id == proposal_id)
    )
    if existing is not None:
        return WorkflowRecordView.model_validate(existing)

    link_cap = next(
        (
            lnk.max_units
            for lnk in bundle.world.transit_links
            if lnk.from_facility_id == proposal.from_facility_id
            and lnk.to_facility_id == proposal.to_facility_id
        ),
        1000,
    )
    med = next((m for m in bundle.world.medicines if m.medicine_id == proposal.medicine_id), None)
    min_sl = med.minimum_remaining_shelf_life_for_transfer if med is not None else 14
    begin_immediate(session)
    wf = register_transfer_proposal_workflow(
        session,
        proposal=proposal,
        link_max_units=link_cap,
        min_shelf_life_days=min_sl,
        snapshot_fingerprint=bundle.cache_key,
    )
    session.commit()
    return WorkflowRecordView.model_validate(wf)


def get_procurement_overview(
    session: Session,
    *,
    actor: User,
    facility_id: str | None = None,
    medicine_id: str | None = None,
) -> ProcurementOverviewResponse:
    """Retrieve Module 04 procurement plans (Scenarios A/B/C) scoped by actor."""
    if facility_id:
        _enforce_actor_facilities(actor, (facility_id,))
    bundle = load_computed_bundle(session)
    allowed = _allowed_facility_ids_for_actor(actor, bundle.world)

    filtered_sugs = tuple(
        s
        for s in bundle.procurement.suggestions
        if s.facility_id in allowed
        and (facility_id is None or s.facility_id == facility_id)
        and (medicine_id is None or s.medicine_id == medicine_id)
    )
    scoped_summary = bundle.procurement.model_copy(
        update={
            "suggestions": filtered_sugs,
            "facilities_analysed": len({s.facility_id for s in filtered_sugs}),
            "reorder_alert_count": sum(
                1 for s in filtered_sugs if s.procurement_action.value == "ORDER_NOW"
            ),
            "emergency_review_count": sum(
                1
                for s in filtered_sugs
                if s.procurement_action.value == "EMERGENCY_REVIEW_REQUIRED"
            ),
            "total_committed_order_units": sum(s.final_order_quantity or 0 for s in filtered_sugs),
        }
    )
    return ProcurementOverviewResponse(
        as_of_date=bundle.world.as_of_date,
        summary=scoped_summary,
        suppliers=bundle.world.suppliers,
        inbound_shipments=bundle.world.inbound_shipments,
    )


def queue_procurement_suggestion_workflow(
    session: Session,
    *,
    actor: User,
    suggestion_id: str,
) -> WorkflowRecordView:
    """Ensure an actionable Module 04 suggestion is registered in Module 06 workflows."""
    bundle = load_computed_bundle(session)
    suggestion = next(
        (s for s in bundle.procurement.suggestions if s.suggestion_id == suggestion_id), None
    )
    if suggestion is None:
        raise ResourceNotFoundError(
            code="SUGGESTION_NOT_FOUND",
            message=f"Procurement suggestion {suggestion_id!r} was not found.",
        )
    _enforce_actor_facilities(actor, (suggestion.facility_id,))
    existing = session.scalar(
        select(WorkflowRecord).where(WorkflowRecord.source_recommendation_id == suggestion_id)
    )
    if existing is not None:
        return WorkflowRecordView.model_validate(existing)

    supplier = next(
        (s for s in bundle.world.suppliers if s.medicine_id == suggestion.medicine_id), None
    )
    if supplier is None:
        raise WorkflowValidationError(
            code="NO_SUPPLIER_AVAILABLE",
            message=f"No configured supplier exists for medicine {suggestion.medicine_id!r}.",
        )
    begin_immediate(session)
    wf = register_procurement_suggestion_workflow(
        session,
        suggestion=suggestion,
        supplier=supplier,
        snapshot_fingerprint=bundle.cache_key,
    )
    session.commit()
    return WorkflowRecordView.model_validate(wf)


def get_entity_explanation(
    session: Session,
    *,
    actor: User,
    entity_type: str,
    entity_id: str,
    depth: ExplanationDepth = ExplanationDepth.STANDARD,
) -> DecisionExplanation:
    """Generate deterministic Module 05 evidence-backed explanation for any domain item."""
    bundle = load_computed_bundle(session)
    ctx = ExplanationContext(depth=depth)
    kind = entity_type.strip().upper()

    if kind == "STOCKOUT":
        # entity_id encoded as "FAC-B:MED-X" or "FAC-B__MED-X"
        sep = ":" if ":" in entity_id else "__"
        parts = entity_id.split(sep, 1)
        if len(parts) != 2:
            raise WorkflowValidationError(
                code="INVALID_EXPLANATION_TARGET",
                message="STOCKOUT entity_id must use '<facility_id>:<medicine_id>' format.",
            )
        fac_id, med_id = parts
        _enforce_actor_facilities(actor, (fac_id,))
        fc = bundle.forecast_by_pair.get((fac_id, med_id))
        if fc is None:
            raise ResourceNotFoundError(code="NOT_FOUND", message="Forecast not found.")
        return explain_stockout(StockoutExplanationInput(forecast=fc, context=ctx))

    if kind == "EXPIRY":
        for summary in bundle.expiry_summaries:
            for batch_res in summary.batch_results:
                if batch_res.batch_id == entity_id:
                    _enforce_actor_facilities(actor, (summary.facility_id,))
                    fc = bundle.forecast_by_pair.get((summary.facility_id, summary.medicine_id))
                    return explain_batch_expiry(
                        ExpiryExplanationInput(
                            batch_result=batch_res,
                            expiry_summary=summary,
                            forecast=fc,
                            context=ctx,
                        )
                    )
        raise ResourceNotFoundError(code="NOT_FOUND", message=f"Batch {entity_id!r} not found.")

    if kind == "REDISTRIBUTION":
        prop = next(
            (p for p in bundle.redistribution.proposals if p.proposal_id == entity_id), None
        )
        if prop is None:
            raise ResourceNotFoundError(
                code="NOT_FOUND", message=f"Proposal {entity_id!r} not found."
            )
        _enforce_actor_facilities(actor, (prop.from_facility_id, prop.to_facility_id))
        return explain_transfer_proposal(
            RedistributionExplanationInput(
                proposal=prop,
                rejected_candidates=bundle.redistribution.rejected_candidates,
                donor_forecast=bundle.forecast_by_pair.get(
                    (prop.from_facility_id, prop.medicine_id)
                ),
                receiver_forecast=bundle.forecast_by_pair.get(
                    (prop.to_facility_id, prop.medicine_id)
                ),
                context=ctx,
            )
        )

    if kind == "PROCUREMENT":
        sug = next(
            (s for s in bundle.procurement.suggestions if s.suggestion_id == entity_id), None
        )
        if sug is None:
            raise ResourceNotFoundError(
                code="NOT_FOUND", message=f"Suggestion {entity_id!r} not found."
            )
        _enforce_actor_facilities(actor, (sug.facility_id,))
        rel_props = extract_proposals_for_facility_medicine(
            redistribution_summary=bundle.redistribution,
            facility_id=sug.facility_id,
            medicine_id=sug.medicine_id,
        )
        return explain_procurement_suggestion(
            ProcurementExplanationInput(
                suggestion=sug,
                forecast=bundle.forecast_by_pair.get((sug.facility_id, sug.medicine_id)),
                transfer_proposals=rel_props,
                context=ctx,
            )
        )

    if kind == "NETWORK":
        return explain_network(
            NetworkExplanationInput(
                snapshot_date=bundle.world.as_of_date,
                redistribution_summary=bundle.redistribution,
                procurement_summary=bundle.procurement,
                forecasts=bundle.forecasts,
                expiry_summaries=bundle.expiry_summaries,
                context=ctx,
            )
        )

    raise WorkflowValidationError(
        code="UNSUPPORTED_EXPLANATION_TYPE",
        message=f"Unsupported explanation entity_type {entity_type!r}.",
    )


def get_simulation_baseline(session: Session) -> SimulationBaselineResponse:
    """Return read-only Digital Twin baseline and catalog entities for building scenarios."""
    bundle = load_computed_bundle(session)
    return SimulationBaselineResponse(
        snapshot_id=bundle.digital_twin_snapshot.metadata.snapshot_id,
        snapshot_fingerprint=bundle.digital_twin_snapshot.metadata.snapshot_fingerprint,
        as_of_date=bundle.world.as_of_date,
        default_horizon_days=bundle.settings.default_simulation_horizon_days,
        facilities=bundle.world.facilities,
        medicines=bundle.world.medicines,
        transit_links=bundle.world.transit_links,
        suppliers=bundle.world.suppliers,
        inbound_shipments=bundle.world.inbound_shipments,
        baseline_result=bundle.baseline_simulation,
    )


def _validate_simulation_facility_scope(actor: User, req: RunSimulationRequest) -> None:
    targets: list[str] = []
    for ev in req.events:
        fac_id = getattr(ev, "facility_id", None)
        if isinstance(fac_id, str):
            targets.append(fac_id)
    for iv in req.interventions:
        for attr in ("facility_id", "from_facility_id", "to_facility_id"):
            val = getattr(iv, attr, None)
            if isinstance(val, str):
                targets.append(val)
    if targets:
        _enforce_actor_facilities(actor, tuple(sorted(set(targets))))


def _to_scenario_definition(
    bundle: ComputedNetworkBundle,
    req: RunSimulationRequest,
    actor: User,
) -> ScenarioDefinition:
    cfg = SimulationConfiguration(
        redistribution_config=RedistributionConfig(
            target_cover_days=bundle.settings.target_cover_days,
            donor_protection_horizon_days=bundle.settings.donor_protection_horizon_days,
            safety_stock_z_score=bundle.settings.safety_stock_z_score,
        ),
        procurement_config=ProcurementConfig(
            target_cover_days=bundle.settings.procurement_target_cover_days,
            default_z_score=bundle.settings.safety_stock_z_score,
        ),
    )
    return ScenarioDefinition(
        scenario_id=req.scenario_id,
        scenario_name=req.scenario_name,
        description=req.description,
        base_snapshot_id=bundle.digital_twin_snapshot.metadata.snapshot_id,
        base_snapshot_fingerprint=bundle.digital_twin_snapshot.metadata.snapshot_fingerprint,
        simulation_start_date=bundle.world.as_of_date,
        simulation_horizon_days=req.simulation_horizon_days,
        events=req.events,
        interventions=req.interventions,
        configuration=cfg,
        created_by_reference=f"ROLE-{actor.role}",
    )


def execute_what_if_simulation(
    session: Session,
    *,
    actor: User,
    req: RunSimulationRequest,
) -> DigitalTwinSimulationResult:
    """Execute read-only Module 07 simulation in isolation and persist history."""
    _validate_simulation_facility_scope(actor, req)
    bundle = load_computed_bundle(session)
    try:
        scen_def = _to_scenario_definition(bundle, req, actor)
        result = run_scenario_simulation(bundle.digital_twin_snapshot, scen_def)
    except DigitalTwinValidationError as exc:
        raise WorkflowValidationError(code="INVALID_SIMULATION_SCENARIO", message=str(exc)) from exc

    existing = session.get(SimulationRunRecord, result.provenance.run_id)
    if existing is None:
        begin_immediate(session)
        session.add(
            SimulationRunRecord(
                run_id=result.provenance.run_id,
                scenario_id=req.scenario_id,
                scenario_name=req.scenario_name,
                created_by_user_id=actor.id,
                base_snapshot_fingerprint=result.provenance.snapshot_fingerprint,
                request_json=req.model_dump_json(),
                result_json=result.model_dump_json(),
            )
        )
        session.commit()
    return result


def execute_scenario_comparison(
    session: Session,
    *,
    actor: User,
    req: CompareScenariosRequest,
) -> MultiScenarioComparisonResult:
    """Compare multiple read-only scenarios cleanly against identical isolated snapshot."""
    for sc in req.scenarios:
        _validate_simulation_facility_scope(actor, sc)
    bundle = load_computed_bundle(session)
    try:
        defs = tuple(_to_scenario_definition(bundle, sc, actor) for sc in req.scenarios)
        return compare_scenarios(bundle.digital_twin_snapshot, defs)
    except DigitalTwinValidationError as exc:
        raise WorkflowValidationError(code="INVALID_SCENARIO_COMPARISON", message=str(exc)) from exc


def list_simulation_runs(
    session: Session,
    *,
    page: int = 1,
    page_size: int = 25,
) -> PaginatedSimulationRunsResponse:
    """List saved read-only simulation runs newest-first."""
    rows = tuple(
        session.scalars(
            select(SimulationRunRecord).order_by(SimulationRunRecord.created_at.desc())
        ).all()
    )
    summaries: list[SimulationRunSummaryItem] = []
    for row in rows:
        parsed = DigitalTwinSimulationResult.model_validate_json(row.result_json)
        summaries.append(
            SimulationRunSummaryItem(
                run_id=row.run_id,
                scenario_id=row.scenario_id,
                scenario_name=row.scenario_name,
                base_snapshot_fingerprint=row.base_snapshot_fingerprint,
                created_at=row.created_at,
                shortage_delta=-parsed.comparison.unmet_demand_reduced_units,
                wastage_delta=-parsed.comparison.wastage_avoided_units,
                stockout_incidents_delta=(
                    parsed.scenario_metrics.stockout_risk_count
                    - parsed.baseline_metrics.stockout_risk_count
                ),
            )
        )
    paged, total = _paginate_tuple(tuple(summaries), page, page_size)
    return PaginatedSimulationRunsResponse(items=paged, total=total, page=page, page_size=page_size)


def get_network_overview(
    session: Session,
    *,
    actor: User,
    severity: FindingSeverity | None = None,
) -> NetworkOverviewResponse:
    """Retrieve Module 08 network topology and bottleneck findings scoped by actor."""
    bundle = load_computed_bundle(session)
    allowed = _allowed_facility_ids_for_actor(actor, bundle.world)
    rep = bundle.network_report

    findings = tuple(
        f
        for f in rep.findings
        if (not f.affected_facility_ids or any(fid in allowed for fid in f.affected_facility_ids))
        and (severity is None or f.severity == severity)
    )
    aff_facs = tuple(sorted({fid for f in findings for fid in f.affected_facility_ids}))
    aff_meds = tuple(sorted({mid for f in findings for mid in f.affected_medicine_ids}))
    scoped_report = rep.model_copy(
        update={
            "findings": findings,
            "critical_findings": sum(1 for f in findings if f.severity == FindingSeverity.CRITICAL),
            "high_findings": sum(1 for f in findings if f.severity == FindingSeverity.HIGH),
            "medium_findings": sum(1 for f in findings if f.severity == FindingSeverity.MEDIUM),
            "low_findings": sum(1 for f in findings if f.severity == FindingSeverity.LOW),
            "structural_only_findings": sum(
                1 for f in findings if f.severity == FindingSeverity.STRUCTURAL_ONLY
            ),
            "unknown_findings": sum(1 for f in findings if f.severity == FindingSeverity.UNKNOWN),
            "affected_facilities": aff_facs,
            "affected_medicines": aff_meds,
        }
    )

    risk_rank = {
        RiskTier.UNKNOWN: 0,
        RiskTier.LOW: 1,
        RiskTier.MEDIUM: 2,
        RiskTier.HIGH: 3,
        RiskTier.CRITICAL: 4,
    }
    nodes: list[GraphNodeView] = []
    for fac in bundle.world.facilities:
        if fac.facility_id not in allowed:
            continue
        fac_fcs = [fc for fc in bundle.forecasts if fc.facility_id == fac.facility_id]
        worst_risk = max(
            (fc.risk_tier for fc in fac_fcs), key=lambda r: risk_rank[r], default=RiskTier.LOW
        )
        bn_cnt = sum(1 for f in findings if fac.facility_id in f.affected_facility_ids)
        nodes.append(
            GraphNodeView(
                node_id=fac.facility_id,
                label=fac.facility_name,
                node_type=fac.facility_type,
                risk_tier=worst_risk.value,
                usable_stock=sum(fc.usable_stock for fc in fac_fcs),
                bottleneck_count=bn_cnt,
            )
        )

    single_route_links = set(rep.network_dependency_summary.critical_connectivity_link_ids)
    disruption_counts: dict[str, int] = {}
    for obs in bundle.world.route_disruption_observations:
        disruption_counts[obs.transit_link_id] = disruption_counts.get(obs.transit_link_id, 0) + 1

    edges = tuple(
        GraphEdgeView(
            link_id=lnk.link_id,
            from_facility_id=lnk.from_facility_id,
            to_facility_id=lnk.to_facility_id,
            transit_days=lnk.transit_days,
            max_units=lnk.max_units,
            is_single_route=lnk.link_id in single_route_links,
            disruption_count=disruption_counts.get(lnk.link_id, 0),
        )
        for lnk in bundle.world.transit_links
        if lnk.from_facility_id in allowed or lnk.to_facility_id in allowed
    )
    return NetworkOverviewResponse(report=scoped_report, nodes=tuple(nodes), edges=edges)


def _resolve_scope(actor: User) -> AuthorisedReportScope:
    try:
        return resolve_authorised_scope(
            role=actor.role,
            is_active=actor.is_active,
            assigned_facility_id=actor.assigned_facility_id,
        )
    except ReportingAuthorizationError as exc:
        raise ForbiddenError(code="REPORT_ACCESS_DENIED", message=str(exc)) from exc


def generate_and_store_report(
    session: Session,
    *,
    actor: User,
    req: GenerateReportRequest,
) -> GeneratedReportDetailResponse:
    """Build deterministic Module 09 report across Modules 01-08 and persist snapshot."""
    bundle = load_computed_bundle(session)
    scope = _resolve_scope(actor)
    rf = ReportFilter(
        facility_ids=req.facility_ids,
        medicine_ids=req.medicine_ids,
    )
    try:
        validate_filter_against_scope(rf, scope)
    except ReportingAuthorizationError as exc:
        raise ForbiddenError(code="REPORT_SCOPE_DENIED", message=str(exc)) from exc

    as_of = bundle.world.as_of_date
    wfs, decs, audits, audit_verif = read_sanitised_governance_from_db(
        session,
        actor=actor,
        scope=scope,
        verify_chain=scope.allow_audit_details,
    )
    saved_sims = tuple(
        DigitalTwinSimulationResult.model_validate_json(row.result_json)
        for row in session.scalars(select(SimulationRunRecord)).all()
    )
    snap = create_report_snapshot(
        snapshot_id=f"RSNAP-{bundle.cache_key[:10]}-V{bundle.state_version}",
        as_of_date=as_of,
        reporting_period_start=as_of - datetime.timedelta(days=89),
        reporting_period_end=as_of,
        facilities=bundle.world.facilities,
        medicines=bundle.world.medicines,
        forecasts=bundle.forecasts,
        batches=bundle.world.batches,
        expiry_summaries=bundle.expiry_summaries,
        expiry_observations=bundle.world.expiry_observations,
        inventory_observations=bundle.world.historical_inventory_observations,
        consumption_histories=bundle.world.consumption_histories,
        transit_links=bundle.world.transit_links,
        redistribution_summaries=(bundle.redistribution,),
        suppliers=bundle.world.suppliers,
        supplier_deliveries=bundle.world.supplier_deliveries,
        supplier_shares=bundle.world.supplier_shares,
        inbound_shipments=bundle.world.inbound_shipments,
        procurement_summaries=(bundle.procurement,),
        route_disruption_observations=bundle.world.route_disruption_observations,
        explanations=(bundle.network_explanation,),
        workflows=wfs,
        decisions=decs,
        audit_entries=audits,
        audit_verification=audit_verif,
        digital_twin_results=saved_sims,
        network_report=bundle.network_report,
    )
    report = generate_operational_report(
        snap,
        report_filter=rf,
        scope=scope,
        config=ReportConfig(),
        pagination=PaginationSpec(page=req.page, page_size=req.page_size),
        categories=tuple(ReportCategory),
    )

    scope_key = f"{scope.role.value}:{scope.assigned_facility_id or 'ALL'}"
    existing = session.get(GeneratedReportRecord, report.report_id)
    if existing is None:
        begin_immediate(session)
        existing = GeneratedReportRecord(
            report_id=report.report_id,
            snapshot_id=report.snapshot_metadata.report_snapshot_id,
            title=req.title,
            created_by_user_id=actor.id,
            role_scope_key=scope_key,
            report_json=report.model_dump_json(),
        )
        session.add(existing)
        session.commit()
    return GeneratedReportDetailResponse(
        report_id=report.report_id,
        title=existing.title,
        created_at=existing.created_at,
        pdf_capability=detect_pdf_capability(),
        report=report,
    )


def list_generated_reports(
    session: Session,
    *,
    actor: User,
    page: int = 1,
    page_size: int = 25,
) -> PaginatedReportSummariesResponse:
    """List persisted generated reports visible to the actor's role/facility scope."""
    scope = _resolve_scope(actor)
    expected_prefix = f":{scope.assigned_facility_id}" if scope.assigned_facility_id else None
    rows = tuple(
        session.scalars(
            select(GeneratedReportRecord).order_by(GeneratedReportRecord.created_at.desc())
        ).all()
    )
    items: list[ReportSummaryListItem] = []
    for row in rows:
        if expected_prefix is not None and not row.role_scope_key.endswith(expected_prefix):
            continue
        parsed = RegionalOperationalReport.model_validate_json(row.report_json)
        items.append(
            ReportSummaryListItem(
                report_id=row.report_id,
                snapshot_id=row.snapshot_id,
                title=row.title,
                as_of_date=parsed.snapshot_metadata.as_of_date,
                created_at=row.created_at,
                audit_verification_state=parsed.executive_overview.audit_verification_state,
            )
        )
    paged, total = _paginate_tuple(tuple(items), page, page_size)
    return PaginatedReportSummariesResponse(
        items=paged, total=total, page=page, page_size=page_size
    )


def _get_scoped_report_record(
    session: Session, *, actor: User, report_id: str
) -> tuple[GeneratedReportRecord, RegionalOperationalReport]:
    scope = _resolve_scope(actor)
    row = session.get(GeneratedReportRecord, report_id)
    if row is None:
        raise ResourceNotFoundError(
            code="REPORT_NOT_FOUND", message=f"Report {report_id!r} not found."
        )
    if scope.assigned_facility_id is not None and not row.role_scope_key.endswith(
        f":{scope.assigned_facility_id}"
    ):
        raise ForbiddenError(
            code="REPORT_SCOPE_DENIED",
            message="Actor lacks access to this facility-restricted report.",
        )
    return row, RegionalOperationalReport.model_validate_json(row.report_json)


def get_report_detail(
    session: Session, *, actor: User, report_id: str
) -> GeneratedReportDetailResponse:
    """Retrieve a single stored Module 09 operational report."""
    row, report = _get_scoped_report_record(session, actor=actor, report_id=report_id)
    return GeneratedReportDetailResponse(
        report_id=row.report_id,
        title=row.title,
        created_at=row.created_at,
        pdf_capability=detect_pdf_capability(),
        report=report,
    )


def compare_stored_reports(
    session: Session,
    *,
    actor: User,
    previous_report_id: str,
    current_report_id: str,
) -> ReportCompareResponse:
    """Deterministically compare two stored operational reports."""
    _, prev_rep = _get_scoped_report_record(session, actor=actor, report_id=previous_report_id)
    _, curr_rep = _get_scoped_report_record(session, actor=actor, report_id=current_report_id)
    try:
        cmp_res = compare_reports(prev_rep, curr_rep)
    except ReportingCompatibilityError as exc:
        raise WorkflowValidationError(code="INCOMPATIBLE_REPORTS", message=str(exc)) from exc
    return ReportCompareResponse(comparison=cmp_res)


def export_stored_report_json(session: Session, *, actor: User, report_id: str) -> str:
    """Export stored Module 09 report as sanitized deterministic JSON."""
    _, rep = _get_scoped_report_record(session, actor=actor, report_id=report_id)
    return export_report_json(rep)


def export_stored_report_csv(
    session: Session, *, actor: User, report_id: str, table_type: CsvTableType
) -> ReportCsvExportResponse:
    """Export one formula-safe CSV table from a stored Module 09 report."""
    _, rep = _get_scoped_report_record(session, actor=actor, report_id=report_id)
    artifact = export_report_csv(rep, table_type)
    return ReportCsvExportResponse(
        table_type=table_type,
        filename=artifact.filename,
        content=artifact.content_utf8,
    )


def export_stored_report_pdf(
    session: Session, *, actor: User, report_id: str
) -> ReportPdfCapabilityResponse:
    """Return honest PDF availability status + PrintReadyReportDocument from Module 09."""
    _, rep = _get_scoped_report_record(session, actor=actor, report_id=report_id)
    pdf_res = export_report_pdf(rep)
    msg = pdf_res.failure_reason if pdf_res.failure_reason else "PDF rendered successfully."
    return ReportPdfCapabilityResponse(
        status=pdf_res.capability_status,
        message=msg,
        print_ready_document=pdf_res.print_ready_document,
    )


def get_platform_settings(session: Session) -> PlatformSettingsView:
    """Return persisted engine configuration settings with optimistic version."""
    state = ensure_regional_state_seeded(session)
    cfg = PlatformSettingsConfig.model_validate_json(state.settings_json)
    return PlatformSettingsView(
        settings=cfg,
        version=state.version,
        seed=state.seed,
        as_of_date=state.as_of_date,
        updated_at=state.updated_at,
    )


def update_platform_settings(
    session: Session,
    *,
    admin_user: User,
    payload: UpdatePlatformSettingsRequest,
    request_id: str,
) -> PlatformSettingsView:
    """Atomically update engine parameters with optimistic versioning and audit logging."""
    begin_immediate(session)
    state = ensure_regional_state_seeded(session)
    if state.version != payload.expected_version:
        raise WorkflowConflictError(
            code="SETTINGS_VERSION_CONFLICT",
            message=(
                f"Settings modified concurrently (expected v{payload.expected_version}, "
                f"actual v{state.version})."
            ),
        )
    before_cfg = PlatformSettingsConfig.model_validate_json(state.settings_json)
    world = RegionalWorldData.model_validate(coerce_json_dates(json.loads(state.snapshot_json)))
    state.settings_json = payload.settings.model_dump_json()
    state.version = state.version + 1
    sync_operational_state_and_seed_workflows(
        session,
        world=world,
        settings=payload.settings,
        seed_workflows=False,
    )
    append_audit_event(
        session,
        actor_user_id=admin_user.id,
        actor_role=admin_user.role,
        action=AuditAction.SETTINGS_UPDATED,
        entity_type="PlatformSettings",
        entity_id=state.state_key,
        previous_status=f"v{payload.expected_version}",
        new_status=f"v{state.version}",
        reason=payload.reason,
        request_id=request_id,
        before_state=before_cfg.model_dump(mode="json"),
        after_state=payload.settings.model_dump(mode="json"),
    )
    session.commit()
    clear_bundle_cache()
    return PlatformSettingsView(
        settings=payload.settings,
        version=state.version,
        seed=state.seed,
        as_of_date=state.as_of_date,
        updated_at=state.updated_at,
    )


def get_dashboard_timeseries(
    session: Session,
    *,
    actor: User,
    facility_id: str | None = None,
    medicine_id: str | None = None,
    range_key: str = "1M",
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    display_timezone: str = DEFAULT_DISPLAY_TIMEZONE,
) -> DashboardTimeSeriesResponse:
    """Aggregate observed historical demand, receipts, inventory levels, and forward forecasts."""
    bundle = load_computed_bundle(session)
    allowed_facs = _allowed_facility_ids_for_actor(actor, bundle.world)
    fac_map = {f.facility_id: f for f in bundle.world.facilities}
    med_map = {m.medicine_id: m for m in bundle.world.medicines}

    # Resolve target facility–medicine pair (default to top urgent authorized pair)
    scoped_forecasts = [fc for fc in bundle.forecasts if fc.facility_id in allowed_facs]
    if facility_id is not None:
        _enforce_actor_facilities(actor, (facility_id,))
        scoped_forecasts = [fc for fc in scoped_forecasts if fc.facility_id == facility_id]
    if medicine_id is not None:
        scoped_forecasts = [fc for fc in scoped_forecasts if fc.medicine_id == medicine_id]

    if not scoped_forecasts:
        raise ResourceNotFoundError(
            code="FORECAST_NOT_FOUND",
            message="No authorized facility-medicine forecast pair found for timeseries.",
        )

    risk_priority = {
        RiskTier.CRITICAL: 0,
        RiskTier.HIGH: 1,
        RiskTier.MEDIUM: 2,
        RiskTier.LOW: 3,
        RiskTier.UNKNOWN: 4,
    }
    target_fc = min(
        scoped_forecasts,
        key=lambda fc: (risk_priority[fc.risk_tier], fc.facility_id, fc.medicine_id),
    )
    target_fac = target_fc.facility_id
    target_med = target_fc.medicine_id
    as_of = bundle.world.as_of_date

    # Extract actual stored daily consumption & delivery receipts for this pair
    hist_series = next(
        (
            h.records
            for h in bundle.world.consumption_histories
            if h.facility_id == target_fac and h.medicine_id == target_med
        ),
        (),
    )
    demand_by_date: dict[datetime.date, float] = {r.date: float(r.units_used) for r in hist_series}
    receipts_by_date: dict[datetime.date, float] = {}
    for deliv in bundle.world.supplier_deliveries:
        if deliv.facility_id == target_fac and deliv.medicine_id == target_med:
            receipts_by_date[deliv.actual_date] = receipts_by_date.get(
                deliv.actual_date, 0.0
            ) + float(deliv.quantity_delivered)

    # Compute exact earliest history date (up to 365d back)
    earliest_hist = min(demand_by_date.keys(), default=as_of - datetime.timedelta(days=364))
    horizon_days = 7 if range_key == "7D" else 14

    if range_key == "7D":
        win_start = as_of - datetime.timedelta(days=6)
        win_end = as_of + datetime.timedelta(days=horizon_days)
    elif range_key == "1M":
        win_start = as_of - datetime.timedelta(days=29)
        win_end = as_of + datetime.timedelta(days=horizon_days)
    elif range_key == "6M":
        win_start = as_of - datetime.timedelta(days=182)
        win_end = as_of
    elif range_key == "1Y":
        win_start = as_of - datetime.timedelta(days=364)
        win_end = as_of
    else:
        win_start = start_date if start_date is not None else as_of - datetime.timedelta(days=29)
        win_end = end_date if end_date is not None else as_of + datetime.timedelta(days=14)
        if win_end < win_start:
            raise WorkflowValidationError(
                code="INVALID_DATE_RANGE",
                message="end_date cannot precede start_date.",
            )

    # Reconstruct continuous conserved daily stock S(t) anchored at usable_stock on as_of_date
    # Walking backwards: S(d-1) = max(0.0, S(d) + demand(d) - receipts(d))
    walk_start = min(win_start, earliest_hist)
    stock_by_date: dict[datetime.date, float] = {as_of: float(target_fc.usable_stock)}
    cursor_d = as_of
    while cursor_d > walk_start:
        cur_s = stock_by_date[cursor_d]
        prev_d = cursor_d - datetime.timedelta(days=1)
        prev_s = max(
            0.0, cur_s + demand_by_date.get(cursor_d, 0.0) - receipts_by_date.get(cursor_d, 0.0)
        )
        stock_by_date[prev_d] = round(prev_s, 2)
        cursor_d = prev_d

    # Forward daily projections anchored cleanly to target_fc.daily_forecasts
    fc_by_date = {pt.forecast_date: pt for pt in target_fc.daily_forecasts}
    max_fc_date = max(fc_by_date.keys(), default=as_of)
    cur_fwd_stock = float(target_fc.usable_stock)
    fwd_cursor = as_of + datetime.timedelta(days=1)
    while fwd_cursor <= max(win_end, max_fc_date):
        fpt = fc_by_date.get(fwd_cursor)
        pred_u = float(fpt.predicted_units) if fpt and fpt.predicted_units is not None else 0.0
        cur_fwd_stock = max(0.0, cur_fwd_stock - pred_u)
        stock_by_date[fwd_cursor] = round(cur_fwd_stock, 2)
        fwd_cursor += datetime.timedelta(days=1)

    # Build monthly navigation summary strip across available 12-month history
    monthly_acc: dict[str, list[datetime.date]] = {}
    day_it = earliest_hist
    while day_it <= as_of:
        m_key = day_it.strftime("%Y-%m")
        monthly_acc.setdefault(m_key, []).append(day_it)
        day_it += datetime.timedelta(days=1)

    monthly_strip: list[MonthlyNavBucket] = []
    for m_key in sorted(monthly_acc.keys()):
        days_in_m = monthly_acc[m_key]
        m_demand = sum(demand_by_date.get(d, 0.0) for d in days_in_m)
        closing_inv = stock_by_date.get(days_in_m[-1], 0.0)
        monthly_strip.append(
            MonthlyNavBucket(
                month_key=m_key,
                label=days_in_m[0].strftime("%b %Y"),
                total_demand_units=round(m_demand, 2),
                closing_inventory_units=round(closing_inv, 2),
                days_count=len(days_in_m),
            )
        )

    span_days = (win_end - win_start).days + 1
    use_monthly = range_key in ("6M", "1Y") or (range_key == "CUSTOM" and span_days > 75)
    granularity = "MONTHLY" if use_monthly else "DAILY"
    points: list[DashboardTimeSeriesPoint] = []

    if use_monthly:
        buckets: dict[str, list[datetime.date]] = {}
        d_cur = win_start
        while d_cur <= win_end:
            mk = d_cur.strftime("%Y-%m")
            buckets.setdefault(mk, []).append(d_cur)
            d_cur += datetime.timedelta(days=1)
        for mk in sorted(buckets.keys()):
            b_days = buckets[mk]
            b_dem = sum(
                (
                    demand_by_date.get(d, 0.0)
                    if d <= as_of
                    else float(fc_by_date[d].predicted_units or 0.0)
                    if d in fc_by_date
                    else 0.0
                )
                for d in b_days
            )
            b_rec = sum(receipts_by_date.get(d, 0.0) for d in b_days)
            closing_s = stock_by_date.get(b_days[-1], 0.0)
            series_k = "FORECAST" if b_days[0] > as_of else "OBSERVED"
            points.append(
                DashboardTimeSeriesPoint(
                    bucket_key=mk,
                    label=b_days[0].strftime("%b %y"),
                    start_date=b_days[0],
                    end_date=b_days[-1],
                    demand_units=round(b_dem, 2),
                    inventory_level_units=round(closing_s, 2),
                    lower_demand_bound=None,
                    upper_demand_bound=None,
                    series_kind=series_k,
                    receipts_units=round(b_rec, 2),
                )
            )
    else:
        d_cur = win_start
        while d_cur <= win_end:
            if d_cur <= as_of:
                dem_v = demand_by_date.get(d_cur, 0.0)
                lo_v = None
                hi_v = None
                sk = "OBSERVED"
            else:
                fpt = fc_by_date.get(d_cur)
                dem_v = (
                    float(fpt.predicted_units) if fpt and fpt.predicted_units is not None else 0.0
                )
                lo_v = (
                    float(fpt.lower_prediction_bound)
                    if fpt and fpt.lower_prediction_bound is not None
                    else None
                )
                hi_v = (
                    float(fpt.upper_prediction_bound)
                    if fpt and fpt.upper_prediction_bound is not None
                    else None
                )
                sk = "FORECAST"
            points.append(
                DashboardTimeSeriesPoint(
                    bucket_key=d_cur.isoformat(),
                    label=d_cur.strftime("%d %b"),
                    start_date=d_cur,
                    end_date=d_cur,
                    demand_units=round(dem_v, 2),
                    inventory_level_units=round(stock_by_date.get(d_cur, 0.0), 2),
                    lower_demand_bound=round(lo_v, 2) if lo_v is not None else None,
                    upper_demand_bound=round(hi_v, 2) if hi_v is not None else None,
                    series_kind=sk,
                    receipts_units=round(receipts_by_date.get(d_cur, 0.0), 2),
                )
            )
            d_cur += datetime.timedelta(days=1)

    total_dem = round(sum(p.demand_units for p in points), 2)
    total_rec = round(sum(p.receipts_units for p in points), 2)
    start_s = stock_by_date.get(
        win_start - datetime.timedelta(days=1), stock_by_date.get(win_start, 0.0)
    )
    end_s = points[-1].inventory_level_units if points else float(target_fc.usable_stock)

    return DashboardTimeSeriesResponse(
        facility_id=target_fac,
        facility_name=fac_map[target_fac].facility_name,
        medicine_id=target_med,
        medicine_name=med_map[target_med].medicine_name,
        unit=target_fc.unit,
        range_key=range_key,
        granularity=granularity,
        as_of_date=as_of,
        range_start_date=win_start,
        range_end_date=win_end,
        server_time_utc=current_utc_timestamp(),
        snapshot_generated_at_utc=bundle.snapshot_updated_at,
        display_timezone=display_timezone,
        is_simulated_data=True,
        current_usable_stock=target_fc.usable_stock,
        predicted_stockout_date=target_fc.predicted_stockout_date,
        total_demand_units=total_dem,
        total_receipts_units=total_rec,
        net_stock_change_units=round(end_s - start_s, 2),
        points=tuple(points),
        monthly_strip=tuple(monthly_strip),
    )
