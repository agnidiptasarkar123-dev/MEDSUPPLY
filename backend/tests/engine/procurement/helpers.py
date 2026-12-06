import datetime

from app.engine.expiry.domain import ExpiryBatch, ExpiryMedicineInfo
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    Criticality,
    DailyConsumptionRecord,
    DailyForecastPoint,
    ForecastResponse,
    ReasoningTrace,
    RiskTier,
)
from app.engine.forecasting.risk import (
    calculate_days_of_cover,
    calculate_stockout_date,
    classify_risk,
)
from app.engine.procurement.domain import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    ConstraintStatus,
    FacilityInfo,
    ProposalConstraintChecks,
    ProposalReasonTrace,
    ProposalStatus,
    ProposalTraceCalculations,
    ProposalTraceInputs,
    SafetyStockOverride,
    TransferProposal,
)


def make_facility(facility_id: str = "FAC-1") -> FacilityInfo:
    return FacilityInfo(facility_id=facility_id, facility_name=f"Facility {facility_id}")


def make_medicine(medicine_id: str = "MED-1", min_shelf_life: int = 14) -> ExpiryMedicineInfo:
    return ExpiryMedicineInfo(
        medicine_id=medicine_id,
        medicine_name=f"Medicine {medicine_id}",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        minimum_remaining_shelf_life_for_transfer=min_shelf_life,
    )


def make_history(
    *,
    as_of_date: datetime.date,
    values: list[float],
) -> tuple[DailyConsumptionRecord, ...]:
    start = as_of_date - datetime.timedelta(days=len(values))
    return tuple(
        DailyConsumptionRecord(
            date=start + datetime.timedelta(days=idx),
            units_used=val,
        )
        for idx, val in enumerate(values)
    )


def make_forecast(
    *,
    facility_id: str = "FAC-1",
    medicine_id: str = "MED-1",
    as_of_date: datetime.date = datetime.date(2026, 4, 1),
    usable_stock: int = 100,
    daily_demands: list[float] | None = None,
    expired_stock: int = 0,
    confidence: ConfidenceStatus = ConfidenceStatus.HIGH,
    demand_std: float | None = 2.0,
) -> ForecastResponse:
    demands = daily_demands if daily_demands is not None else [10.0] * 35
    pts = tuple(
        DailyForecastPoint(
            forecast_date=as_of_date + datetime.timedelta(days=i),
            weekday=(as_of_date + datetime.timedelta(days=i)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=d,
            lower_prediction_bound=max(0.0, d - 1.0),
            upper_prediction_bound=d + 1.0,
        )
        for i, d in enumerate(demands)
    )
    avg_demand = (
        sum(demands[:7]) / 7.0
        if len(demands) >= 7 and confidence != ConfidenceStatus.INSUFFICIENT_DATA
        else None
    )
    if avg_demand is not None and avg_demand > 1e-9:
        doc = calculate_days_of_cover(usable_stock, avg_demand)
        stockout_date, _ = calculate_stockout_date(as_of_date, usable_stock, doc)
        tier = classify_risk(doc)
    else:
        doc = None
        stockout_date = None
        tier = RiskTier.UNKNOWN

    return ForecastResponse(
        facility_id=facility_id,
        facility_name=f"Facility {facility_id}",
        medicine_id=medicine_id,
        medicine_name=f"Medicine {medicine_id}",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of_date,
        usable_stock=usable_stock,
        expired_stock=expired_stock,
        forecast_daily_demand=avg_demand,
        demand_std=demand_std if avg_demand is not None else None,
        demand_lower_bound=max(0.0, avg_demand - 1.0) if avg_demand is not None else None,
        demand_upper_bound=avg_demand + 1.0 if avg_demand is not None else None,
        days_of_cover=doc,
        predicted_stockout_date=stockout_date,
        risk_tier=tier,
        observation_count=35 if confidence != ConfidenceStatus.INSUFFICIENT_DATA else 5,
        observation_coverage=1.0 if confidence != ConfidenceStatus.INSUFFICIENT_DATA else 5 / 90.0,
        confidence_status=confidence,
        data_quality_warnings=(),
        forecast_horizon_days=len(pts),
        daily_forecasts=pts,
        reasoning_trace=ReasoningTrace(
            inputs_used="test",
            historical_period="test",
            usable_inventory_calculation="test",
            smoothing_alpha="test",
            weekday_adjustment_method="test",
            forecast_daily_demand="test",
            confidence_interval_methodology="test",
            days_of_cover_formula="test",
            risk_threshold_applied="test",
            predicted_stockout_date="test",
            data_quality_warnings=(),
        ),
    )


def make_batch(
    *,
    batch_id: str = "B1",
    facility_id: str = "FAC-1",
    medicine_id: str = "MED-1",
    quantity: int = 100,
    expiry_date: datetime.date = datetime.date(2026, 9, 1),
) -> ExpiryBatch:
    return ExpiryBatch(
        batch_id=batch_id,
        facility_id=facility_id,
        medicine_id=medicine_id,
        quantity=quantity,
        expiry_date=expiry_date,
    )


def make_supplier(
    *,
    supplier_id: str = "SUP-1",
    medicine_id: str = "MED-1",
    lead_time_days: int = 5,
    minimum_order_quantity: int = 10,
    order_multiple: int = 10,
    maximum_order_quantity: int | None = None,
    minimum_shelf_life_on_delivery: int | None = 180,
) -> SupplierOption:
    return SupplierOption(
        supplier_id=supplier_id,
        supplier_name=f"Supplier {supplier_id}",
        medicine_id=medicine_id,
        lead_time_days=lead_time_days,
        minimum_order_quantity=minimum_order_quantity,
        order_multiple=order_multiple,
        maximum_order_quantity=maximum_order_quantity,
        minimum_shelf_life_on_delivery=minimum_shelf_life_on_delivery,
    )


def make_shipment(
    *,
    inbound_id: str = "INB-1",
    facility_id: str = "FAC-1",
    medicine_id: str = "MED-1",
    quantity: int = 50,
    expected_arrival_date: datetime.date = datetime.date(2026, 4, 3),
    status: InboundStatus = InboundStatus.CONFIRMED,
    source_type: InboundSourceType = InboundSourceType.SUPPLIER_PO,
    expected_batch_expiry_date: datetime.date | None = datetime.date(2026, 10, 1),
) -> InboundShipment:
    return InboundShipment(
        inbound_id=inbound_id,
        facility_id=facility_id,
        medicine_id=medicine_id,
        quantity=quantity,
        expected_arrival_date=expected_arrival_date,
        status=status,
        source_type=source_type,
        expected_batch_expiry_date=expected_batch_expiry_date,
    )


def make_transfer_proposal(
    *,
    proposal_id: str = "PROP-1",
    as_of_date: datetime.date = datetime.date(2026, 4, 1),
    from_facility_id: str = "DONOR-1",
    to_facility_id: str = "FAC-1",
    medicine_id: str = "MED-1",
    quantity: int = 40,
    expected_arrival_date: datetime.date = datetime.date(2026, 4, 3),
    donor_batch_expiry_date: datetime.date = datetime.date(2026, 8, 1),
) -> TransferProposal:
    transit_days = max(1, (expected_arrival_date - as_of_date).days)
    return TransferProposal(
        proposal_id=proposal_id,
        as_of_date=as_of_date,
        from_facility_id=from_facility_id,
        to_facility_id=to_facility_id,
        medicine_id=medicine_id,
        batch_id="DONOR-B1",
        link_id="LINK-1",
        quantity=quantity,
        transit_days=transit_days,
        departure_date=as_of_date,
        expected_arrival_date=expected_arrival_date,
        donor_projected_stock_before_transfer=200.0,
        donor_protected_reserve=100,
        donor_remaining_surplus=100.0 - quantity,
        receiver_projected_stock_at_arrival=10.0,
        receiver_need=80.0,
        receiver_risk_before_transfer=RiskTier.CRITICAL,
        receiver_risk_after_proposed_transfer=RiskTier.MEDIUM,
        donor_risk_after_proposed_transfer=RiskTier.LOW,
        donor_batch_expiry_date=donor_batch_expiry_date,
        remaining_shelf_life_on_arrival=(donor_batch_expiry_date - expected_arrival_date).days,
        projected_wastage_avoided=10.0,
        status=ProposalStatus.PROPOSED,
        confidence_status=ConfidenceStatus.HIGH,
        reason_trace=ProposalReasonTrace(
            proposal_id=proposal_id,
            medicine_id=medicine_id,
            source_facility=from_facility_id,
            destination_facility=to_facility_id,
            inputs=ProposalTraceInputs(
                donor_usable_stock=200,
                donor_safety_stock=20,
                donor_protection_demand=80.0,
                recipient_projected_stock_at_arrival=10.0,
                transit_days=transit_days,
                batch_expiry=donor_batch_expiry_date,
            ),
            calculations=ProposalTraceCalculations(
                donor_protected_reserve=100,
                donor_surplus_before_transfer=100.0,
                donor_surplus_after_transfer=100.0 - quantity,
                receiver_need_at_arrival=80.0,
                receiver_absorption_capacity=float(quantity),
                projected_wastage_avoided=10.0,
            ),
            constraints=ProposalConstraintChecks(
                donor_safety=ConstraintStatus.PASS,
                transit_timing=ConstraintStatus.PASS,
                minimum_shelf_life=ConstraintStatus.PASS,
                link_capacity=ConstraintStatus.PASS,
                receiver_absorption=ConstraintStatus.PASS,
            ),
            decision=ProposalStatus.PROPOSED,
            receiver_selection_reason="test",
            donor_selection_reason="test",
            safety_stock_explanation="test",
            surplus_explanation="test",
            quantity_derivation="test",
            transport_feasibility_explanation="test",
            batch_suitability_explanation="test",
            wastage_avoidance_explanation="test",
            rejected_alternatives_summary=(),
        ),
        rejected_alternatives=(),
    )


def make_procurement_input(
    *,
    facility_id: str = "FAC-1",
    medicine_id: str = "MED-1",
    as_of_date: datetime.date = datetime.date(2026, 4, 1),
    batches: tuple[ExpiryBatch, ...] | None = None,
    daily_demands: list[float] | None = None,
    history_values: list[float] | None = None,
    suppliers: tuple[SupplierOption, ...] | None = None,
    inbound_shipments: tuple[InboundShipment, ...] = (),
    transfer_proposals: tuple[TransferProposal, ...] = (),
    safety_stock_override: SafetyStockOverride | None = None,
    explicitly_reserved_stock: int = 0,
    confidence: ConfidenceStatus = ConfidenceStatus.HIGH,
    config: ProcurementConfig | None = None,
) -> ProcurementFacilityMedicineInput:
    effective_batches = (
        batches
        if batches is not None
        else (
            make_batch(
                batch_id="B1",
                facility_id=facility_id,
                medicine_id=medicine_id,
                quantity=50,
                expiry_date=as_of_date + datetime.timedelta(days=120),
            ),
        )
    )
    usable = sum(
        b.quantity for b in effective_batches if b.expiry_date >= as_of_date and b.quantity > 0
    )
    expired = sum(
        b.quantity for b in effective_batches if b.expiry_date < as_of_date and b.quantity > 0
    )
    hist_vals = history_values if history_values is not None else [8.0, 12.0] * 15
    return ProcurementFacilityMedicineInput(
        facility=make_facility(facility_id),
        medicine=make_medicine(medicine_id),
        forecast=make_forecast(
            facility_id=facility_id,
            medicine_id=medicine_id,
            as_of_date=as_of_date,
            usable_stock=usable,
            expired_stock=expired,
            daily_demands=daily_demands,
            confidence=confidence,
        ),
        batches=effective_batches,
        suppliers=(
            suppliers if suppliers is not None else (make_supplier(medicine_id=medicine_id),)
        ),
        inbound_shipments=inbound_shipments,
        transfer_proposals=transfer_proposals,
        historical_records=make_history(as_of_date=as_of_date, values=hist_vals),
        safety_stock_override=safety_stock_override,
        explicitly_reserved_stock=explicitly_reserved_stock,
        config=config if config is not None else ProcurementConfig(),
    )
