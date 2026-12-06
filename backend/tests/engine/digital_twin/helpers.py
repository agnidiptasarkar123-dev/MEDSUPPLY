import datetime

from app.engine.digital_twin.events import ScenarioEvent
from app.engine.digital_twin.intervention import ScenarioIntervention
from app.engine.digital_twin.scenario import ScenarioDefinition, SimulationConfiguration
from app.engine.digital_twin.service import create_digital_twin_snapshot
from app.engine.digital_twin.snapshot import DigitalTwinSnapshot, WorkflowStateSnapshot
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
)
from app.engine.expiry.service import analyze_facility_medicine_expiry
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
from app.engine.forecasting.service import forecast_facility_medicine
from app.engine.procurement.domain import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    SafetyStockOverride,
    TransitLink,
)

AS_OF = datetime.date(2026, 4, 1)


def make_daily_points(
    *,
    as_of_date: datetime.date = AS_OF,
    horizon_days: int = 30,
    daily_units: float = 10.0,
) -> tuple[DailyForecastPoint, ...]:
    pts: list[DailyForecastPoint] = []
    for off in range(horizon_days):
        dt = as_of_date + datetime.timedelta(days=off)
        pts.append(
            DailyForecastPoint(
                forecast_date=dt,
                weekday=dt.weekday(),
                weekday_name=dt.strftime("%A"),
                weekday_factor=1.0,
                predicted_units=daily_units,
                lower_prediction_bound=max(0.0, daily_units * 0.8),
                upper_prediction_bound=daily_units * 1.2,
            )
        )
    return tuple(pts)


def make_forecast_response(
    *,
    facility_id: str,
    medicine_id: str,
    as_of_date: datetime.date = AS_OF,
    usable_stock: int = 100,
    expired_stock: int = 0,
    daily_units: float = 10.0,
    horizon_days: int = 30,
    confidence_status: ConfidenceStatus = ConfidenceStatus.HIGH,
) -> ForecastResponse:
    pts = make_daily_points(
        as_of_date=as_of_date, horizon_days=horizon_days, daily_units=daily_units
    )
    if confidence_status == ConfidenceStatus.INSUFFICIENT_DATA or daily_units <= 0.0:
        avg_d = None if confidence_status == ConfidenceStatus.INSUFFICIENT_DATA else 0.0
        doc = None
        risk = RiskTier.UNKNOWN
        stockout_dt = None
        low_b = None
        high_b = None
    else:
        avg_d = daily_units
        doc = usable_stock / daily_units
        if doc <= 3.0:
            risk = RiskTier.CRITICAL
        elif doc <= 7.0:
            risk = RiskTier.HIGH
        elif doc <= 14.0:
            risk = RiskTier.MEDIUM
        else:
            risk = RiskTier.LOW
        stockout_dt = as_of_date + datetime.timedelta(days=int(doc))
        low_b = daily_units * 0.8
        high_b = daily_units * 1.2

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
        forecast_daily_demand=avg_d,
        demand_std=1.5 if avg_d is not None else None,
        demand_lower_bound=low_b,
        demand_upper_bound=high_b,
        days_of_cover=doc,
        predicted_stockout_date=stockout_dt,
        risk_tier=risk,
        observation_count=60 if confidence_status != ConfidenceStatus.INSUFFICIENT_DATA else 2,
        observation_coverage=0.95
        if confidence_status != ConfidenceStatus.INSUFFICIENT_DATA
        else 0.1,
        confidence_status=confidence_status,
        data_quality_warnings=(
            ("Insufficient history.",)
            if confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
            else ()
        ),
        forecast_horizon_days=horizon_days,
        daily_forecasts=pts,
        reasoning_trace=ReasoningTrace(
            inputs_used="Synthetic test fixture",
            historical_period="2026-01-01..2026-03-31",
            usable_inventory_calculation=f"usable={usable_stock}",
            smoothing_alpha="0.3",
            weekday_adjustment_method="none",
            forecast_daily_demand=str(avg_d),
            confidence_interval_methodology="residual",
            days_of_cover_formula="usable / daily",
            risk_threshold_applied="<=3 CRITICAL, <=7 HIGH",
            predicted_stockout_date=str(stockout_dt),
            data_quality_warnings=(),
        ),
    )


def make_history_records(
    *,
    as_of_date: datetime.date = AS_OF,
    days: int = 30,
    mean_units: float = 10.0,
) -> tuple[DailyConsumptionRecord, ...]:
    recs: list[DailyConsumptionRecord] = []
    for off in range(days, 0, -1):
        dt = as_of_date - datetime.timedelta(days=off)
        val = mean_units + (1.0 if off % 2 == 0 else -1.0)
        recs.append(DailyConsumptionRecord(date=dt, units_used=max(0.5, val)))
    return tuple(recs)


def make_standard_two_facility_snapshot(
    *,
    as_of_date: datetime.date = AS_OF,
    horizon_days: int = 30,
    donor_qty: int = 400,
    recv_qty: int = 20,
    daily_demand: float = 10.0,
    include_inbound: bool = True,
    donor_expiry_days: int = 120,
    recv_expiry_days: int = 60,
    snapshot_id: str = "SNAP-STD-01",
    confidence_recv: ConfidenceStatus = ConfidenceStatus.HIGH,
) -> DigitalTwinSnapshot:
    facs = (
        RedistributionFacility(
            facility_id="FAC-DONOR",
            facility_name="Central Hub",
            facility_type="hospital",
            transport_capacity=500,
        ),
        RedistributionFacility(
            facility_id="FAC-RECV",
            facility_name="Rural Clinic",
            facility_type="clinic",
            transport_capacity=200,
        ),
    )
    meds = (
        ExpiryMedicineInfo(
            medicine_id="MED-1",
            medicine_name="Amoxicillin",
            unit="tablets",
            criticality=Criticality.ESSENTIAL,
            minimum_remaining_shelf_life_for_transfer=14,
        ),
    )
    batches = (
        ExpiryBatch(
            batch_id="B-DONOR-1",
            facility_id="FAC-DONOR",
            medicine_id="MED-1",
            quantity=donor_qty,
            expiry_date=as_of_date + datetime.timedelta(days=donor_expiry_days),
        ),
        ExpiryBatch(
            batch_id="B-RECV-1",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            quantity=recv_qty,
            expiry_date=as_of_date + datetime.timedelta(days=recv_expiry_days),
        ),
    )
    fc_donor = make_forecast_response(
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        as_of_date=as_of_date,
        usable_stock=donor_qty,
        daily_units=5.0,
        horizon_days=horizon_days,
    )
    fc_recv = make_forecast_response(
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        as_of_date=as_of_date,
        usable_stock=recv_qty,
        daily_units=daily_demand,
        horizon_days=horizon_days,
        confidence_status=confidence_recv,
    )
    histories = (
        HistoricalConsumptionSeries(
            facility_id="FAC-DONOR",
            medicine_id="MED-1",
            records=make_history_records(as_of_date=as_of_date, days=30, mean_units=5.0),
        ),
        HistoricalConsumptionSeries(
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            records=make_history_records(as_of_date=as_of_date, days=30, mean_units=daily_demand),
        ),
    )
    links = (
        TransitLink(
            link_id="LNK-D-TO-R",
            from_facility_id="FAC-DONOR",
            to_facility_id="FAC-RECV",
            transit_days=2,
            max_units=100,
        ),
    )
    suppliers = (
        SupplierOption(
            supplier_id="SUP-1",
            supplier_name="Global Health Pharma",
            medicine_id="MED-1",
            lead_time_days=4,
            minimum_order_quantity=20,
            order_multiple=10,
            maximum_order_quantity=500,
            minimum_shelf_life_on_delivery=180,
        ),
    )
    inbounds = (
        (
            InboundShipment(
                inbound_id="INB-CON-1",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=50,
                expected_arrival_date=as_of_date + datetime.timedelta(days=3),
                status=InboundStatus.CONFIRMED,
                source_type=InboundSourceType.SUPPLIER_PO,
                expected_batch_expiry_date=as_of_date + datetime.timedelta(days=120),
                minimum_shelf_life_on_delivery=90,
            ),
            InboundShipment(
                inbound_id="INB-DONE-1",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=25,
                expected_arrival_date=as_of_date - datetime.timedelta(days=1),
                status=InboundStatus.COMPLETED,
                source_type=InboundSourceType.SUPPLIER_PO,
                expected_batch_expiry_date=as_of_date + datetime.timedelta(days=90),
            ),
        )
        if include_inbound
        else ()
    )
    overrides = (
        SafetyStockOverride(facility_id="FAC-DONOR", medicine_id="MED-1", safety_stock_units=15),
    )
    wf_states = (
        WorkflowStateSnapshot(
            workflow_id="WF-SNAPSHOT-1",
            recommendation_type="TRANSFER",
            facility_id="FAC-DONOR",
            to_facility_id="FAC-RECV",
            medicine_id="MED-1",
            batch_id="B-DONOR-1",
            quantity=30,
            status="PROPOSED",
        ),
    )

    return create_digital_twin_snapshot(
        snapshot_id=snapshot_id,
        as_of_date=as_of_date,
        source_version="v1.0-synthetic",
        simulator_seed=42,
        facilities=facs,
        medicines=meds,
        batches=batches,
        forecasts=(fc_donor, fc_recv),
        consumption_histories=histories,
        transit_links=links,
        suppliers=suppliers,
        inbound_shipments=inbounds,
        workflow_states=wf_states,
        safety_stock_overrides=overrides,
    )


def make_scenario(
    snapshot: DigitalTwinSnapshot,
    *,
    scenario_id: str = "SCEN-1",
    scenario_name: str = "Test Scenario",
    description: str = "Synthetic digital twin what-if evaluation.",
    horizon_days: int = 14,
    events: tuple[ScenarioEvent, ...] = (),
    interventions: tuple[ScenarioIntervention, ...] = (),
    configuration: SimulationConfiguration | None = None,
) -> ScenarioDefinition:
    return ScenarioDefinition(
        scenario_id=scenario_id,
        scenario_name=scenario_name,
        description=description,
        base_snapshot_id=snapshot.metadata.snapshot_id,
        base_snapshot_fingerprint=snapshot.metadata.snapshot_fingerprint,
        simulation_start_date=snapshot.metadata.as_of_date,
        simulation_horizon_days=horizon_days,
        events=events,
        interventions=interventions,
        configuration=configuration or SimulationConfiguration(),
    )


def make_full_engine_regional_snapshot(
    *,
    n_facilities: int = 6,
    n_medicines: int = 24,
    history_days: int = 90,
    horizon_days: int = 30,
    as_of_date: datetime.date = AS_OF,
    with_expiry_summaries: bool = True,
) -> DigitalTwinSnapshot:
    """Build large realistic synthetic regional snapshot using Modules 01 & 02 engines."""
    facilities: list[RedistributionFacility] = []
    medicines: list[ExpiryMedicineInfo] = []
    batches: list[ExpiryBatch] = []
    forecasts: list[ForecastResponse] = []
    histories: list[HistoricalConsumptionSeries] = []
    expiries: list[FacilityMedicineExpirySummary] = []
    suppliers: list[SupplierOption] = []
    links: list[TransitLink] = []
    inbounds: list[InboundShipment] = []

    for f_idx in range(n_facilities):
        fid = f"FAC-{f_idx + 1:02d}"
        facilities.append(
            RedistributionFacility(
                facility_id=fid,
                facility_name=f"Facility {f_idx + 1}",
                facility_type="hub" if f_idx == 0 else "clinic",
                transport_capacity=1000,
            )
        )
        if f_idx > 0:
            links.append(
                TransitLink(
                    link_id=f"LNK-01-{f_idx + 1:02d}",
                    from_facility_id="FAC-01",
                    to_facility_id=fid,
                    transit_days=1 + (f_idx % 3),
                    max_units=200,
                )
            )

    for m_idx in range(n_medicines):
        mid = f"MED-{m_idx + 1:02d}"
        med = ExpiryMedicineInfo(
            medicine_id=mid,
            medicine_name=f"Essential Medicine {m_idx + 1}",
            unit="units",
            criticality=Criticality.ESSENTIAL if m_idx < 12 else Criticality.STANDARD,
            minimum_remaining_shelf_life_for_transfer=14,
        )
        medicines.append(med)
        suppliers.append(
            SupplierOption(
                supplier_id=f"SUP-{m_idx + 1:02d}",
                supplier_name=f"Supplier {m_idx + 1}",
                medicine_id=mid,
                lead_time_days=4 + (m_idx % 3),
                minimum_order_quantity=20,
                order_multiple=10,
                maximum_order_quantity=2000,
                minimum_shelf_life_on_delivery=180,
            )
        )

    base_hist = make_history_records(as_of_date=as_of_date, days=history_days, mean_units=8.0)
    for f_idx, fac in enumerate(facilities):
        fac_info = FacilityInfo(facility_id=fac.facility_id, facility_name=fac.facility_name)
        for m_idx, med in enumerate(medicines):
            b_qty = 450 if f_idx == 0 else (25 if m_idx % 2 == 0 else 110)
            exp_days = 150 if f_idx == 0 else (20 if m_idx % 4 == 0 else 90)
            bid = f"B-{fac.facility_id}-{med.medicine_id}"
            eb = ExpiryBatch(
                batch_id=bid,
                facility_id=fac.facility_id,
                medicine_id=med.medicine_id,
                quantity=b_qty,
                expiry_date=as_of_date + datetime.timedelta(days=exp_days),
            )
            batches.append(eb)
            histories.append(
                HistoricalConsumptionSeries(
                    facility_id=fac.facility_id,
                    medicine_id=med.medicine_id,
                    records=base_hist,
                )
            )
            fc = forecast_facility_medicine(
                ForecastInput(
                    facility=fac_info,
                    medicine=med,
                    as_of_date=as_of_date,
                    consumption_history=base_hist,
                    inventory_batches=(
                        InventoryBatch(batch_id=bid, quantity=b_qty, expiry_date=eb.expiry_date),
                    ),
                    forecast_horizon_days=horizon_days,
                )
            )
            forecasts.append(fc)
            if with_expiry_summaries and m_idx < 2 and f_idx < 2:
                expiries.append(
                    analyze_facility_medicine_expiry(
                        ExpiryInput(
                            facility=fac_info,
                            medicine=med,
                            batches=(eb,),
                            forecast=fc,
                            config=ExpiryConfig(expiry_window_days=horizon_days),
                        )
                    )
                )
            if f_idx == 1 and m_idx < 4:
                inbounds.append(
                    InboundShipment(
                        inbound_id=f"INB-{fac.facility_id}-{med.medicine_id}",
                        facility_id=fac.facility_id,
                        medicine_id=med.medicine_id,
                        quantity=60,
                        expected_arrival_date=as_of_date + datetime.timedelta(days=4),
                        status=InboundStatus.CONFIRMED,
                        source_type=InboundSourceType.SUPPLIER_PO,
                        expected_batch_expiry_date=as_of_date + datetime.timedelta(days=180),
                    )
                )

    return create_digital_twin_snapshot(
        snapshot_id="SNAP-REGIONAL-BENCH",
        as_of_date=as_of_date,
        source_version="v1.0-bench",
        simulator_seed=77,
        facilities=tuple(facilities),
        medicines=tuple(medicines),
        batches=tuple(batches),
        forecasts=tuple(forecasts),
        consumption_histories=tuple(histories),
        expiry_summaries=tuple(expiries),
        transit_links=tuple(links),
        suppliers=tuple(suppliers),
        inbound_shipments=tuple(inbounds),
    )
