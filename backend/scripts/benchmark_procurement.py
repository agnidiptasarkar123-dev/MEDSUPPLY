"""Performance benchmark for Module 04 (Procurement Planning Engine)."""

from __future__ import annotations

import datetime
import time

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
from app.engine.procurement import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    SupplierOption,
    plan_facility_medicine_procurement,
    plan_network_procurement,
)
from app.engine.redistribution.domain import (
    ConstraintStatus,
    FacilityInfo,
    ProposalConstraintChecks,
    ProposalReasonTrace,
    ProposalStatus,
    ProposalTraceCalculations,
    ProposalTraceInputs,
    TransferProposal,
)


def _build_snapshot(
    *,
    fac_idx: int,
    med_idx: int,
    as_of_date: datetime.date,
    batch_count: int = 4,
    supplier_count: int = 3,
    inbound_count: int = 3,
) -> ProcurementFacilityMedicineInput:
    fac_id = f"FAC-{fac_idx:02d}"
    med_id = f"MED-{med_idx:02d}"
    base_demand = 8.0 + (med_idx % 5) * 3.0
    pts = tuple(
        DailyForecastPoint(
            forecast_date=as_of_date + datetime.timedelta(days=d),
            weekday=(as_of_date + datetime.timedelta(days=d)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=base_demand,
            lower_prediction_bound=max(0.0, base_demand - 2.0),
            upper_prediction_bound=base_demand + 2.0,
        )
        for d in range(45)
    )
    batches = tuple(
        ExpiryBatch(
            batch_id=f"{fac_id}-{med_id}-B{b}",
            facility_id=fac_id,
            medicine_id=med_id,
            quantity=15 + (b * 5 if fac_idx % 2 == 0 else 40),
            expiry_date=as_of_date + datetime.timedelta(days=30 + b * 45),
        )
        for b in range(batch_count)
    )
    usable = sum(b.quantity for b in batches)
    history = tuple(
        DailyConsumptionRecord(
            date=as_of_date - datetime.timedelta(days=60 - i),
            units_used=base_demand + (2.0 if i % 2 == 0 else -2.0),
        )
        for i in range(60)
    )
    suppliers = tuple(
        SupplierOption(
            supplier_id=f"SUP-{med_id}-{s}",
            supplier_name=f"Supplier {s}",
            medicine_id=med_id,
            lead_time_days=4 + s * 2,
            minimum_order_quantity=20 + s * 10,
            order_multiple=10,
            maximum_order_quantity=500 if s == 0 else None,
            minimum_shelf_life_on_delivery=180,
        )
        for s in range(supplier_count)
    )
    shipments = tuple(
        InboundShipment(
            inbound_id=f"INB-{fac_id}-{med_id}-{k}",
            facility_id=fac_id,
            medicine_id=med_id,
            quantity=25,
            expected_arrival_date=as_of_date + datetime.timedelta(days=k + 1),
            status=InboundStatus.CONFIRMED if k % 2 == 0 else InboundStatus.APPROVED,
            source_type=(
                InboundSourceType.SUPPLIER_PO
                if k % 2 == 0
                else InboundSourceType.INTER_FACILITY_TRANSFER
            ),
            expected_batch_expiry_date=as_of_date + datetime.timedelta(days=180),
        )
        for k in range(inbound_count)
    )
    proposals = (
        TransferProposal(
            proposal_id=f"PROP-{fac_id}-{med_id}",
            as_of_date=as_of_date,
            from_facility_id="FAC-HUB",
            to_facility_id=fac_id,
            medicine_id=med_id,
            batch_id="HUB-B1",
            link_id="LINK-HUB",
            quantity=30,
            transit_days=2,
            departure_date=as_of_date,
            expected_arrival_date=as_of_date + datetime.timedelta(days=2),
            donor_projected_stock_before_transfer=300.0,
            donor_protected_reserve=100,
            donor_remaining_surplus=170.0,
            receiver_projected_stock_at_arrival=20.0,
            receiver_need=80.0,
            receiver_risk_before_transfer=RiskTier.CRITICAL,
            receiver_risk_after_proposed_transfer=RiskTier.MEDIUM,
            donor_risk_after_proposed_transfer=RiskTier.LOW,
            donor_batch_expiry_date=as_of_date + datetime.timedelta(days=120),
            remaining_shelf_life_on_arrival=118,
            projected_wastage_avoided=5.0,
            status=ProposalStatus.PROPOSED,
            confidence_status=ConfidenceStatus.HIGH,
            reason_trace=ProposalReasonTrace(
                proposal_id=f"PROP-{fac_id}-{med_id}",
                medicine_id=med_id,
                source_facility="FAC-HUB",
                destination_facility=fac_id,
                inputs=ProposalTraceInputs(
                    donor_usable_stock=300,
                    donor_safety_stock=20,
                    donor_protection_demand=80.0,
                    recipient_projected_stock_at_arrival=20.0,
                    transit_days=2,
                    batch_expiry=as_of_date + datetime.timedelta(days=120),
                ),
                calculations=ProposalTraceCalculations(
                    donor_protected_reserve=100,
                    donor_surplus_before_transfer=200.0,
                    donor_surplus_after_transfer=170.0,
                    receiver_need_at_arrival=80.0,
                    receiver_absorption_capacity=30.0,
                    projected_wastage_avoided=5.0,
                ),
                constraints=ProposalConstraintChecks(
                    donor_safety=ConstraintStatus.PASS,
                    transit_timing=ConstraintStatus.PASS,
                    minimum_shelf_life=ConstraintStatus.PASS,
                    link_capacity=ConstraintStatus.PASS,
                    receiver_absorption=ConstraintStatus.PASS,
                ),
                decision=ProposalStatus.PROPOSED,
                receiver_selection_reason="bench",
                donor_selection_reason="bench",
                safety_stock_explanation="bench",
                surplus_explanation="bench",
                quantity_derivation="bench",
                transport_feasibility_explanation="bench",
                batch_suitability_explanation="bench",
                wastage_avoidance_explanation="bench",
                rejected_alternatives_summary=(),
            ),
            rejected_alternatives=(),
        ),
    )

    forecast = ForecastResponse(
        facility_id=fac_id,
        facility_name=f"Facility {fac_id}",
        medicine_id=med_id,
        medicine_name=f"Medicine {med_id}",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of_date,
        usable_stock=usable,
        expired_stock=0,
        forecast_daily_demand=base_demand,
        demand_std=2.0,
        demand_lower_bound=max(0.0, base_demand - 2.0),
        demand_upper_bound=base_demand + 2.0,
        days_of_cover=usable / base_demand,
        predicted_stockout_date=as_of_date + datetime.timedelta(days=int(usable / base_demand)),
        risk_tier=RiskTier.HIGH,
        observation_count=60,
        observation_coverage=1.0,
        confidence_status=ConfidenceStatus.HIGH,
        data_quality_warnings=(),
        forecast_horizon_days=len(pts),
        daily_forecasts=pts,
        reasoning_trace=ReasoningTrace(
            inputs_used="bench",
            historical_period="bench",
            usable_inventory_calculation="bench",
            smoothing_alpha="bench",
            weekday_adjustment_method="bench",
            forecast_daily_demand="bench",
            confidence_interval_methodology="bench",
            days_of_cover_formula="bench",
            risk_threshold_applied="bench",
            predicted_stockout_date="bench",
            data_quality_warnings=(),
        ),
    )
    return ProcurementFacilityMedicineInput(
        facility=FacilityInfo(facility_id=fac_id, facility_name=f"Facility {fac_id}"),
        medicine=ExpiryMedicineInfo(
            medicine_id=med_id,
            medicine_name=f"Medicine {med_id}",
            unit="tablets",
            criticality=Criticality.ESSENTIAL,
            minimum_remaining_shelf_life_for_transfer=30,
        ),
        forecast=forecast,
        batches=batches,
        suppliers=suppliers,
        inbound_shipments=shipments,
        transfer_proposals=proposals,
        historical_records=history,
        config=ProcurementConfig(),
    )


def main() -> None:
    """Execute Module 04 benchmark workloads and print timing metrics."""
    as_of = datetime.date(2026, 4, 1)

    single_item = _build_snapshot(fac_idx=1, med_idx=1, as_of_date=as_of)
    t0 = time.perf_counter()
    for _ in range(50):
        _ = plan_facility_medicine_procurement(single_item)
    single_ms = ((time.perf_counter() - t0) / 50.0) * 1000.0

    network_items = tuple(
        _build_snapshot(fac_idx=f, med_idx=m, as_of_date=as_of) for f in range(6) for m in range(24)
    )
    network_input = ProcurementNetworkInput(as_of_date=as_of, items=network_items)

    _ = plan_network_procurement(network_input)
    times_ms: list[float] = []
    for _ in range(5):
        start = time.perf_counter()
        summary = plan_network_procurement(network_input)
        times_ms.append((time.perf_counter() - start) * 1000.0)
    network_ms = min(times_ms)

    large_batches_item = _build_snapshot(
        fac_idx=99,
        med_idx=99,
        as_of_date=as_of,
        batch_count=100,
        supplier_count=10,
        inbound_count=20,
    )
    t1 = time.perf_counter()
    _ = plan_facility_medicine_procurement(large_batches_item)
    large_ms = (time.perf_counter() - t1) * 1000.0

    print(f"Single facility-medicine procurement avg: {single_ms:.2f} ms")
    print(
        f"Full network (6 facilities x 24 medicines = {len(network_items)} combinations) "
        f"min: {network_ms:.2f} ms (suggestions={len(summary.suggestions)})"
    )
    print(f"Heavy single item (100 batches, 10 suppliers, 20 inbound): {large_ms:.2f} ms")


if __name__ == "__main__":
    main()
