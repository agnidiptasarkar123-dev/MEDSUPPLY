import datetime
import json
import math
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.expiry.domain import ExpiryBatch, ExpiryMedicineInfo
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    Criticality,
    DailyConsumptionRecord,
    DailyForecastPoint,
    FacilityInfo,
    ForecastInput,
    ForecastResponse,
    InventoryBatch,
    ReasoningTrace,
    RiskTier,
)
from app.engine.forecasting.inventory import calculate_usable_stock
from app.engine.forecasting.risk import calculate_days_of_cover, classify_risk
from app.engine.forecasting.service import forecast_facility_medicine
from app.engine.procurement import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    ProcurementAction,
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    SupplierOption,
    plan_facility_medicine_procurement,
)
from app.engine.redistribution.domain import SafetyStockOverride
from app.models.regional_platform import RegionalStateRecord
from app.models.workflow import (
    SimulatedOperationalState,
    TransferWorkflowStatus,
    WorkflowKind,
    WorkflowRecord,
)
from app.schemas.platform import PlatformSettingsConfig, RegionalWorldData, coerce_json_dates
from app.services.concurrency_service import get_active_reserved_quantity


@dataclass(frozen=True, slots=True)
class RevalidationOutcome:
    """Result of approval-time live snapshot verification using Modules 01–04."""

    passed: bool
    failure_code: str | None = None
    detail: str = ""
    current_fingerprint: str = ""


def _build_forecast_from_state(
    *,
    facility_id: str,
    medicine_id: str,
    as_of_date: datetime.date,
    usable_stock: int,
    daily_demand: float,
    horizon_days: int = 45,
) -> ForecastResponse:
    pts = tuple(
        DailyForecastPoint(
            forecast_date=as_of_date + datetime.timedelta(days=idx),
            weekday=(as_of_date + datetime.timedelta(days=idx)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=daily_demand,
            lower_prediction_bound=max(0.0, daily_demand - 1.0),
            upper_prediction_bound=daily_demand + 1.0,
        )
        for idx in range(horizon_days)
    )
    doc = calculate_days_of_cover(usable_stock, daily_demand) if daily_demand > 0 else None
    risk = classify_risk(doc) if doc is not None else RiskTier.UNKNOWN
    return ForecastResponse(
        facility_id=facility_id,
        facility_name=facility_id,
        medicine_id=medicine_id,
        medicine_name=medicine_id,
        unit="units",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of_date,
        usable_stock=usable_stock,
        expired_stock=0,
        forecast_daily_demand=daily_demand,
        demand_std=1.0,
        demand_lower_bound=max(0.0, daily_demand - 1.0),
        demand_upper_bound=daily_demand + 1.0,
        days_of_cover=doc,
        predicted_stockout_date=(
            as_of_date + datetime.timedelta(days=int(doc)) if doc is not None else None
        ),
        risk_tier=risk,
        observation_count=30,
        observation_coverage=1.0,
        confidence_status=ConfidenceStatus.HIGH,
        data_quality_warnings=(),
        forecast_horizon_days=horizon_days,
        daily_forecasts=pts,
        reasoning_trace=ReasoningTrace(
            inputs_used="revalidation",
            historical_period="30d",
            usable_inventory_calculation="calculate_usable_stock",
            smoothing_alpha="revalidation",
            weekday_adjustment_method="revalidation",
            forecast_daily_demand=str(daily_demand),
            confidence_interval_methodology="empirical",
            days_of_cover_formula="usable / demand",
            risk_threshold_applied="default",
            predicted_stockout_date="revalidation",
            data_quality_warnings=(),
        ),
    )


@dataclass(frozen=True, slots=True)
class _RegionalPairContext:
    forecast: ForecastResponse
    history: tuple[DailyConsumptionRecord, ...]
    inbound_shipments: tuple[InboundShipment, ...]
    settings: PlatformSettingsConfig


def _load_regional_pair_context(
    session: Session,
    *,
    facility_id: str,
    medicine_id: str,
    as_of_date: datetime.date,
    inv_batches: tuple[InventoryBatch, ...],
    expected_daily_demand: float,
    horizon_days: int,
) -> _RegionalPairContext | None:
    state = session.get(RegionalStateRecord, "CURRENT_REGION")
    if state is None:
        return None
    world = RegionalWorldData.model_validate(coerce_json_dates(json.loads(state.snapshot_json)))
    settings = PlatformSettingsConfig.model_validate_json(state.settings_json)
    fac = next((f for f in world.facilities if f.facility_id == facility_id), None)
    med = next((m for m in world.medicines if m.medicine_id == medicine_id), None)
    if fac is None or med is None:
        return None
    hist = next(
        (
            h.records
            for h in world.consumption_histories
            if h.facility_id == facility_id and h.medicine_id == medicine_id
        ),
        (),
    )
    fc = forecast_facility_medicine(
        ForecastInput(
            facility=fac,
            medicine=med,
            as_of_date=as_of_date,
            consumption_history=hist,
            inventory_batches=inv_batches,
            forecast_horizon_days=max(
                horizon_days, settings.forecast_horizon_days, settings.expiry_window_days + 1
            ),
            alpha=settings.smoothing_alpha,
        )
    )
    if (
        fc.forecast_daily_demand is None
        or abs(expected_daily_demand - fc.forecast_daily_demand) > 1e-4
    ):
        return None
    pair_inbound = tuple(
        s
        for s in world.inbound_shipments
        if s.facility_id == facility_id and s.medicine_id == medicine_id
    )
    return _RegionalPairContext(
        forecast=fc,
        history=hist,
        inbound_shipments=pair_inbound,
        settings=settings,
    )


def revalidate_transfer_at_approval(
    session: Session,
    *,
    workflow: WorkflowRecord,
    reviewed_quantity: int,
    source_recommendation_id: str,
) -> RevalidationOutcome:
    """Revalidate donor batch, safety reserve, shelf life, route, and recipient need."""
    if workflow.source_recommendation_id != source_recommendation_id:
        return RevalidationOutcome(
            passed=False,
            failure_code="RECOMMENDATION_ID_MISMATCH",
            detail="Submitted source_recommendation_id does not match persisted workflow.",
        )
    if workflow.original_quantity != reviewed_quantity:
        return RevalidationOutcome(
            passed=False,
            failure_code="REVIEWED_QUANTITY_MISMATCH",
            detail=(
                f"Submitted reviewed_quantity ({reviewed_quantity}) differs from persisted "
                f"proposal quantity ({workflow.original_quantity})."
            ),
        )

    assert workflow.batch_id is not None and workflow.to_facility_id is not None
    snapshot_meta = json.loads(workflow.payload_snapshot_json)
    transit_days = int(snapshot_meta.get("transit_days", 2))
    link_max_units = int(snapshot_meta.get("link_max_units", workflow.original_quantity))
    min_shelf_life = int(snapshot_meta.get("min_shelf_life_days", 14))

    donor_batches = session.scalars(
        select(SimulatedOperationalState).where(
            SimulatedOperationalState.facility_id == workflow.facility_id,
            SimulatedOperationalState.medicine_id == workflow.medicine_id,
        )
    ).all()
    target_batch = next((b for b in donor_batches if b.batch_id == workflow.batch_id), None)
    if target_batch is None:
        return RevalidationOutcome(
            passed=False,
            failure_code="DONOR_BATCH_MISSING",
            detail=f"Donor batch {workflow.batch_id!r} no longer exists in simulated stock.",
        )

    as_of = target_batch.as_of_date
    if target_batch.expiry_date < as_of:
        return RevalidationOutcome(
            passed=False,
            failure_code="DONOR_BATCH_EXPIRED",
            detail=(
                f"Donor batch {workflow.batch_id!r} expired on "
                f"{target_batch.expiry_date.isoformat()}."
            ),
        )

    expected_arrival = as_of + datetime.timedelta(days=transit_days)
    remaining_shelf = (target_batch.expiry_date - expected_arrival).days
    if remaining_shelf < min_shelf_life:
        return RevalidationOutcome(
            passed=False,
            failure_code="INSUFFICIENT_SHELF_LIFE",
            detail=(
                f"Remaining shelf life on arrival ({remaining_shelf}d) is below minimum "
                f"({min_shelf_life}d)."
            ),
        )

    if reviewed_quantity > link_max_units:
        return RevalidationOutcome(
            passed=False,
            failure_code="ROUTE_CAPACITY_EXCEEDED",
            detail=f"Quantity ({reviewed_quantity}) exceeds route capacity ({link_max_units}).",
        )

    # Compute available donor stock net of existing active reservations!
    active_reserved_on_batch = get_active_reserved_quantity(
        session,
        facility_id=workflow.facility_id,
        medicine_id=workflow.medicine_id,
        batch_id=workflow.batch_id,
        exclude_workflow_id=workflow.workflow_id,
    )
    available_on_batch = target_batch.quantity - active_reserved_on_batch
    if available_on_batch < reviewed_quantity:
        return RevalidationOutcome(
            passed=False,
            failure_code="INSUFFICIENT_AVAILABLE_BATCH_STOCK",
            detail=(
                f"Batch {workflow.batch_id!r} has only {available_on_batch} unreserved units "
                f"(qty={target_batch.quantity}, reserved={active_reserved_on_batch})."
            ),
        )

    inv_batches = []
    for row in donor_batches:
        other_res = get_active_reserved_quantity(
            session,
            facility_id=row.facility_id,
            medicine_id=row.medicine_id,
            batch_id=row.batch_id,
            exclude_workflow_id=workflow.workflow_id,
        )
        net_qty = max(0, row.quantity - other_res)
        inv_batches.append(
            InventoryBatch(batch_id=row.batch_id, quantity=net_qty, expiry_date=row.expiry_date)
        )
    donor_usable = calculate_usable_stock(inv_batches, as_of)
    donor_ctx = _load_regional_pair_context(
        session,
        facility_id=workflow.facility_id,
        medicine_id=workflow.medicine_id,
        as_of_date=as_of,
        inv_batches=tuple(inv_batches),
        expected_daily_demand=target_batch.daily_demand,
        horizon_days=target_batch.protection_horizon_days,
    )
    if donor_ctx is not None:
        prot_demand = sum(
            pt.predicted_units or 0.0
            for pt in donor_ctx.forecast.daily_forecasts[: target_batch.protection_horizon_days]
        )
        donor_protected_reserve_f = max(prot_demand, float(target_batch.safety_stock_units))
        donor_surplus = max(0, math.floor(donor_usable - donor_protected_reserve_f))
        donor_protected_reserve = round(donor_protected_reserve_f)
    else:
        donor_protected_reserve = (
            int(round(target_batch.daily_demand * target_batch.protection_horizon_days))
            + target_batch.safety_stock_units
        )
        donor_surplus = donor_usable - donor_protected_reserve

    if donor_surplus < reviewed_quantity:
        return RevalidationOutcome(
            passed=False,
            failure_code="DONOR_SAFETY_RESERVE_VIOLATED",
            detail=(
                f"Current verified donor surplus ({donor_surplus} units after protecting "
                f"{donor_protected_reserve} units) is below {reviewed_quantity} units."
            ),
        )

    recv_rows = session.scalars(
        select(SimulatedOperationalState).where(
            SimulatedOperationalState.facility_id == workflow.to_facility_id,
            SimulatedOperationalState.medicine_id == workflow.medicine_id,
        )
    ).all()
    recv_inv = tuple(
        InventoryBatch(batch_id=r.batch_id, quantity=r.quantity, expiry_date=r.expiry_date)
        for r in recv_rows
    )
    recv_usable = calculate_usable_stock(recv_inv, as_of)
    recv_daily = recv_rows[0].daily_demand if recv_rows else 10.0
    recv_cover_days = recv_rows[0].target_cover_days if recv_rows else 14
    recv_ctx = _load_regional_pair_context(
        session,
        facility_id=workflow.to_facility_id,
        medicine_id=workflow.medicine_id,
        as_of_date=as_of,
        inv_batches=recv_inv,
        expected_daily_demand=recv_daily,
        horizon_days=recv_cover_days,
    )
    target_demand = (
        sum(pt.predicted_units or 0.0 for pt in recv_ctx.forecast.daily_forecasts[:recv_cover_days])
        if recv_ctx is not None
        else recv_daily * recv_cover_days
    )
    if recv_usable >= target_demand:
        return RevalidationOutcome(
            passed=False,
            failure_code="RECIPIENT_NO_LONGER_IN_NEED",
            detail=(
                f"Recipient {workflow.to_facility_id!r} usable stock ({recv_usable}) now covers "
                f"target horizon ({recv_daily * recv_cover_days:.1f})."
            ),
        )

    current_fp = f"{target_batch.quantity}:{available_on_batch}:{recv_usable}:{as_of.isoformat()}"
    return RevalidationOutcome(passed=True, current_fingerprint=current_fp)


def revalidate_procurement_at_approval(
    session: Session,
    *,
    workflow: WorkflowRecord,
    reviewed_quantity: int,
    source_recommendation_id: str,
) -> RevalidationOutcome:
    """Recompute procurement need using Module 04 against live persisted stock & transfers."""
    if workflow.source_recommendation_id != source_recommendation_id:
        return RevalidationOutcome(
            passed=False,
            failure_code="RECOMMENDATION_ID_MISMATCH",
            detail="Submitted source_recommendation_id does not match persisted workflow.",
        )
    if workflow.original_quantity != reviewed_quantity:
        return RevalidationOutcome(
            passed=False,
            failure_code="REVIEWED_QUANTITY_MISMATCH",
            detail=(
                f"Submitted reviewed_quantity ({reviewed_quantity}) differs from persisted "
                f"committed order quantity ({workflow.original_quantity})."
            ),
        )

    meta = json.loads(workflow.payload_snapshot_json)
    state_rows = session.scalars(
        select(SimulatedOperationalState).where(
            SimulatedOperationalState.facility_id == workflow.facility_id,
            SimulatedOperationalState.medicine_id == workflow.medicine_id,
        )
    ).all()
    if not state_rows:
        return RevalidationOutcome(
            passed=False,
            failure_code="OPERATIONAL_STATE_MISSING",
            detail="No simulated inventory/demand state found to revalidate procurement.",
        )

    ref_row = state_rows[0]
    as_of = ref_row.as_of_date
    expiry_batches = tuple(
        ExpiryBatch(
            batch_id=r.batch_id,
            facility_id=r.facility_id,
            medicine_id=r.medicine_id,
            quantity=r.quantity,
            expiry_date=r.expiry_date,
        )
        for r in state_rows
    )
    inv_for_proc = tuple(
        InventoryBatch(batch_id=b.batch_id, quantity=b.quantity, expiry_date=b.expiry_date)
        for b in expiry_batches
    )
    usable = calculate_usable_stock(inv_for_proc, as_of)
    lead_t = int(meta.get("lead_time_days", 4))
    proc_ctx = _load_regional_pair_context(
        session,
        facility_id=workflow.facility_id,
        medicine_id=workflow.medicine_id,
        as_of_date=as_of,
        inv_batches=inv_for_proc,
        expected_daily_demand=ref_row.daily_demand,
        horizon_days=lead_t + ref_row.target_cover_days + 5,
    )
    forecast = (
        proc_ctx.forecast
        if proc_ctx is not None
        else _build_forecast_from_state(
            facility_id=workflow.facility_id,
            medicine_id=workflow.medicine_id,
            as_of_date=as_of,
            usable_stock=usable,
            daily_demand=ref_row.daily_demand,
            horizon_days=lead_t + ref_row.target_cover_days + 5,
        )
    )

    supplier = SupplierOption(
        supplier_id=str(meta.get("supplier_id", "SUP-1")),
        supplier_name=str(meta.get("supplier_name", "Primary Supplier")),
        medicine_id=workflow.medicine_id,
        lead_time_days=lead_t,
        minimum_order_quantity=int(meta.get("minimum_order_quantity", 10)),
        order_multiple=int(meta.get("order_multiple", 10)),
        maximum_order_quantity=meta.get("maximum_order_quantity"),
        minimum_shelf_life_on_delivery=meta.get("minimum_shelf_life_on_delivery", 180),
    )

    approved_inbound_workflows = session.scalars(
        select(WorkflowRecord).where(
            WorkflowRecord.recommendation_type == WorkflowKind.TRANSFER.value,
            WorkflowRecord.to_facility_id == workflow.facility_id,
            WorkflowRecord.medicine_id == workflow.medicine_id,
            WorkflowRecord.current_status.in_(
                (TransferWorkflowStatus.APPROVED.value, TransferWorkflowStatus.IN_TRANSIT.value)
            ),
        )
    ).all()
    wf_inbound = tuple(
        InboundShipment(
            inbound_id=f"TRF-{w.workflow_id}",
            facility_id=workflow.facility_id,
            medicine_id=workflow.medicine_id,
            quantity=w.original_quantity,
            expected_arrival_date=as_of + datetime.timedelta(days=2),
            status=InboundStatus.APPROVED,
            source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
        )
        for w in approved_inbound_workflows
    )
    inbound_shipments = (proc_ctx.inbound_shipments if proc_ctx is not None else ()) + wf_inbound
    history = (
        proc_ctx.history
        if proc_ctx is not None
        else tuple(
            DailyConsumptionRecord(
                date=as_of - datetime.timedelta(days=30 - idx),
                units_used=ref_row.daily_demand,
            )
            for idx in range(30)
        )
    )
    proc_target_days = (
        proc_ctx.settings.procurement_target_cover_days
        if proc_ctx is not None
        else ref_row.target_cover_days
    )
    proc_z = proc_ctx.settings.safety_stock_z_score if proc_ctx is not None else 1.65
    recalculated = plan_facility_medicine_procurement(
        ProcurementFacilityMedicineInput(
            facility=FacilityInfo(
                facility_id=workflow.facility_id, facility_name=workflow.facility_id
            ),
            medicine=ExpiryMedicineInfo(
                medicine_id=workflow.medicine_id,
                medicine_name=workflow.medicine_id,
                unit="units",
                criticality=Criticality.ESSENTIAL,
                minimum_remaining_shelf_life_for_transfer=14,
            ),
            forecast=forecast,
            batches=expiry_batches,
            suppliers=(supplier,),
            inbound_shipments=inbound_shipments,
            historical_records=history,
            safety_stock_override=(
                None
                if proc_ctx is not None
                else SafetyStockOverride(
                    facility_id=workflow.facility_id,
                    medicine_id=workflow.medicine_id,
                    safety_stock_units=ref_row.safety_stock_units,
                )
            ),
            config=ProcurementConfig(target_cover_days=proc_target_days, default_z_score=proc_z),
        )
    )

    if (
        recalculated.final_order_quantity != reviewed_quantity
        or recalculated.procurement_action == ProcurementAction.DATA_REVIEW_REQUIRED
    ):
        return RevalidationOutcome(
            passed=False,
            failure_code="PROCUREMENT_NEED_CHANGED",
            detail=(
                f"Live Module 04 recalculation yielded {recalculated.final_order_quantity} units "
                f"({recalculated.procurement_action.value}) vs reviewed {reviewed_quantity} units."
            ),
        )

    return RevalidationOutcome(
        passed=True,
        current_fingerprint=f"{usable}:{len(inbound_shipments)}:{as_of.isoformat()}",
    )
