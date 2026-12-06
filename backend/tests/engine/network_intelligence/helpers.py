import datetime

from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
)
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting.domain import (
    Criticality,
    FacilityInfo,
    ForecastInput,
    InventoryBatch,
)
from app.engine.forecasting.service import forecast_facility_medicine
from app.engine.network_intelligence import (
    HistoricalInventoryObservation,
    NetworkAnalysisSnapshot,
    NetworkSnapshotMetadata,
    ObservationSourceKind,
    RouteDisruptionObservation,
    SanitisedWorkflowEvent,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
)
from app.engine.procurement.domain import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    RedistributionInput,
    SafetyStockOverride,
    TransitLink,
)
from app.engine.redistribution.service import plan_redistribution

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_forecast_response,
    make_history_records,
)


def make_metadata(
    *,
    snapshot_id: str = "NETSNAP-TEST-01",
    as_of_date: datetime.date = AS_OF,
    window_days: int = 90,
    source_fingerprints: dict[str, str] | None = None,
) -> NetworkSnapshotMetadata:
    return NetworkSnapshotMetadata(
        snapshot_id=snapshot_id,
        as_of_date=as_of_date,
        observation_start_date=as_of_date - datetime.timedelta(days=window_days - 1),
        observation_end_date=as_of_date,
        source_fingerprints=source_fingerprints
        if source_fingerprints is not None
        else {"m01": "fp-m01", "m03": "fp-m03"},
        source_contract_versions={"forecasting": "1.0", "redistribution": "1.0"},
    )


def make_inventory_series(
    *,
    facility_id: str = "FAC-RECV",
    medicine_id: str = "MED-1",
    as_of_date: datetime.date = AS_OF,
    days: int = 90,
    stockout_offsets: tuple[int, ...] = (),
    unmet_units_on_stockout: float = 12.0,
) -> tuple[HistoricalInventoryObservation, ...]:
    so_set = set(stockout_offsets)
    items: list[HistoricalInventoryObservation] = []
    for off in range(days):
        dt = as_of_date - datetime.timedelta(days=off)
        is_so = off in so_set
        items.append(
            HistoricalInventoryObservation(
                observation_id=f"INVOBS-{facility_id}-{medicine_id}-{off:03d}",
                facility_id=facility_id,
                medicine_id=medicine_id,
                observation_date=dt,
                usable_stock=0 if is_so else 50,
                stockout_status=is_so,
                unmet_demand_units=unmet_units_on_stockout if is_so else 0.0,
                source_record_id=f"SRC-INV-{facility_id}-{off:03d}",
                source_kind=ObservationSourceKind.HISTORICAL_SIMULATED,
            )
        )
    return tuple(items)


def make_two_facility_network_snapshot(
    *,
    as_of_date: datetime.date = AS_OF,
    donor_qty: int = 400,
    recv_qty: int = 20,
    stockout_offsets: tuple[int, ...] = (1, 5, 10),
    obs_days: int = 90,
) -> NetworkAnalysisSnapshot:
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
            medicine_name="Amoxicillin 500mg",
            unit="tablets",
            criticality=Criticality.ESSENTIAL,
            minimum_remaining_shelf_life_for_transfer=14,
        ),
    )
    batches = (
        ExpiryBatch(
            batch_id="B-DONOR",
            facility_id="FAC-DONOR",
            medicine_id="MED-1",
            quantity=donor_qty,
            expiry_date=as_of_date + datetime.timedelta(days=120),
        ),
        ExpiryBatch(
            batch_id="B-RECV",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            quantity=recv_qty,
            expiry_date=as_of_date + datetime.timedelta(days=60),
        ),
    )
    fc_donor = make_forecast_response(
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        as_of_date=as_of_date,
        usable_stock=donor_qty,
        daily_units=5.0,
        horizon_days=30,
    )
    fc_recv = make_forecast_response(
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        as_of_date=as_of_date,
        usable_stock=recv_qty,
        daily_units=10.0,
        horizon_days=30,
    )
    links = (
        TransitLink(
            link_id="LNK-D-R",
            from_facility_id="FAC-DONOR",
            to_facility_id="FAC-RECV",
            transit_days=2,
            max_units=100,
        ),
    )
    sups = (
        SupplierOption(
            supplier_id="SUP-1",
            supplier_name="Primary Pharma",
            medicine_id="MED-1",
            lead_time_days=5,
            minimum_order_quantity=20,
            order_multiple=10,
            maximum_order_quantity=1000,
            minimum_shelf_life_on_delivery=180,
        ),
    )
    inv_obs = (
        *make_inventory_series(
            facility_id="FAC-DONOR",
            medicine_id="MED-1",
            as_of_date=as_of_date,
            days=obs_days,
            stockout_offsets=(),
        ),
        *make_inventory_series(
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            as_of_date=as_of_date,
            days=obs_days,
            stockout_offsets=stockout_offsets,
        ),
    )
    return NetworkAnalysisSnapshot(
        metadata=make_metadata(as_of_date=as_of_date),
        facilities=facs,
        medicines=meds,
        inventory_observations=inv_obs,
        consumption_histories=(
            HistoricalConsumptionSeries(
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                records=make_history_records(as_of_date=as_of_date, days=30, mean_units=5.0),
            ),
            HistoricalConsumptionSeries(
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                records=make_history_records(as_of_date=as_of_date, days=30, mean_units=10.0),
            ),
        ),
        forecasts=(fc_donor, fc_recv),
        batches=batches,
        transit_links=links,
        suppliers=sups,
    )


def make_full_regional_network_snapshot(
    *,
    n_facilities: int = 6,
    n_medicines: int = 24,
    history_days: int = 90,
    as_of_date: datetime.date = AS_OF,
) -> NetworkAnalysisSnapshot:
    """Build deterministic multi-module regional snapshot for integration & benchmarking."""
    facilities = tuple(
        RedistributionFacility(
            facility_id=f"FAC-{i + 1:02d}",
            facility_name=f"Facility {i + 1}",
            facility_type="hospital" if i < 2 else "clinic",
            transport_capacity=500 if i < 2 else 200,
        )
        for i in range(n_facilities)
    )
    medicines = tuple(
        ExpiryMedicineInfo(
            medicine_id=f"MED-{m + 1:02d}",
            medicine_name=f"Medicine {m + 1}",
            unit="units",
            criticality=Criticality.ESSENTIAL if m % 2 == 0 else Criticality.STANDARD,
            minimum_remaining_shelf_life_for_transfer=14,
        )
        for m in range(n_medicines)
    )
    links: list[TransitLink] = []
    for src_idx in range(min(2, n_facilities)):
        for dst_idx in range(n_facilities):
            if src_idx != dst_idx and (src_idx == 0 or dst_idx % 2 == 0):
                links.append(
                    TransitLink(
                        link_id=f"LNK-{src_idx + 1:02d}-{dst_idx + 1:02d}",
                        from_facility_id=facilities[src_idx].facility_id,
                        to_facility_id=facilities[dst_idx].facility_id,
                        transit_days=2 + (dst_idx % 3),
                        max_units=120 if src_idx == 0 else 80,
                    )
                )

    suppliers: list[SupplierOption] = []
    shares: list[SupplierSupplyShareRecord] = []
    deliveries: list[SupplierDeliveryObservation] = []
    for m_idx, med in enumerate(medicines):
        s1_id = f"SUP-{m_idx + 1:02d}-A"
        suppliers.append(
            SupplierOption(
                supplier_id=s1_id,
                supplier_name=f"Supplier {m_idx + 1}A",
                medicine_id=med.medicine_id,
                lead_time_days=5 if m_idx % 4 != 0 else 18,
                minimum_order_quantity=20,
                order_multiple=10,
                maximum_order_quantity=2000,
                minimum_shelf_life_on_delivery=180,
            )
        )
        if m_idx % 2 == 0:
            s2_id = f"SUP-{m_idx + 1:02d}-B"
            suppliers.append(
                SupplierOption(
                    supplier_id=s2_id,
                    supplier_name=f"Supplier {m_idx + 1}B",
                    medicine_id=med.medicine_id,
                    lead_time_days=6,
                    minimum_order_quantity=20,
                    order_multiple=10,
                    maximum_order_quantity=2000,
                    minimum_shelf_life_on_delivery=180,
                )
            )
            shares.append(
                SupplierSupplyShareRecord(
                    share_id=f"SH-{s1_id}",
                    supplier_id=s1_id,
                    medicine_id=med.medicine_id,
                    supply_share=0.85,
                    total_units_supplied=850,
                    observation_start_date=as_of_date - datetime.timedelta(days=89),
                    observation_end_date=as_of_date,
                    source_record_id=f"SRC-{s1_id}",
                )
            )
            shares.append(
                SupplierSupplyShareRecord(
                    share_id=f"SH-{s2_id}",
                    supplier_id=s2_id,
                    medicine_id=med.medicine_id,
                    supply_share=0.15,
                    total_units_supplied=150,
                    observation_start_date=as_of_date - datetime.timedelta(days=89),
                    observation_end_date=as_of_date,
                    source_record_id=f"SRC-{s2_id}",
                )
            )
        for d_idx in range(4):
            delay = 4 if (m_idx % 3 == 0 and d_idx < 3) else 0
            exp_dt = as_of_date - datetime.timedelta(days=10 * (d_idx + 1))
            act_dt = exp_dt + datetime.timedelta(days=delay)
            deliveries.append(
                SupplierDeliveryObservation(
                    observation_id=f"DELIV-{s1_id}-{d_idx}",
                    supplier_id=s1_id,
                    medicine_id=med.medicine_id,
                    facility_id=facilities[0].facility_id,
                    expected_date=exp_dt,
                    actual_date=act_dt,
                    delay_days=delay,
                    quantity_delivered=100,
                    source_record_id=f"PO-{s1_id}-{d_idx}",
                )
            )

    batches: list[ExpiryBatch] = []
    histories: list[HistoricalConsumptionSeries] = []
    forecasts = []
    expiry_summaries: list[FacilityMedicineExpirySummary] = []
    inv_obs: list[HistoricalInventoryObservation] = []
    inbounds: list[InboundShipment] = []

    base_hist = make_history_records(as_of_date=as_of_date, days=history_days, mean_units=8.0)
    for f_idx, fac in enumerate(facilities):
        finfo = FacilityInfo(facility_id=fac.facility_id, facility_name=fac.facility_name)
        for m_idx, med in enumerate(medicines):
            qty = 450 if f_idx == 0 else (20 if m_idx % 2 == 0 else 110)
            exp_d = 120 if f_idx == 0 else (25 if m_idx % 4 == 0 else 90)
            bid = f"B-{fac.facility_id}-{med.medicine_id}"
            eb = ExpiryBatch(
                batch_id=bid,
                facility_id=fac.facility_id,
                medicine_id=med.medicine_id,
                quantity=qty,
                expiry_date=as_of_date + datetime.timedelta(days=exp_d),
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
                    facility=finfo,
                    medicine=med,
                    as_of_date=as_of_date,
                    consumption_history=base_hist,
                    inventory_batches=(
                        InventoryBatch(batch_id=bid, quantity=qty, expiry_date=eb.expiry_date),
                    ),
                    forecast_horizon_days=31,
                )
            )
            forecasts.append(fc)
            if m_idx < 2 and f_idx < 2:
                expiry_summaries.append(
                    analyze_facility_medicine_expiry(
                        ExpiryInput(
                            facility=finfo,
                            medicine=med,
                            batches=(eb,),
                            forecast=fc,
                            config=ExpiryConfig(expiry_window_days=30),
                        )
                    )
                )
            offsets = (1, 4, 9) if (f_idx >= 2 and m_idx % 3 == 0) else ()
            inv_obs.extend(
                make_inventory_series(
                    facility_id=fac.facility_id,
                    medicine_id=med.medicine_id,
                    as_of_date=as_of_date,
                    days=history_days,
                    stockout_offsets=offsets,
                )
            )
            if f_idx == 2 and m_idx < 2:
                inbounds.append(
                    InboundShipment(
                        inbound_id=f"INB-{fac.facility_id}-{med.medicine_id}",
                        facility_id=fac.facility_id,
                        medicine_id=med.medicine_id,
                        quantity=50,
                        expected_arrival_date=as_of_date + datetime.timedelta(days=4),
                        status=InboundStatus.CONFIRMED,
                        source_type=InboundSourceType.SUPPLIER_PO,
                    )
                )

    redist_sum = plan_redistribution(
        RedistributionInput(
            as_of_date=as_of_date,
            facilities=facilities,
            medicines=medicines[:4],
            batches=tuple(
                b for b in batches if b.medicine_id in {m.medicine_id for m in medicines[:4]}
            ),
            forecasts=tuple(
                f for f in forecasts if f.medicine_id in {m.medicine_id for m in medicines[:4]}
            ),
            expiry_summaries=tuple(expiry_summaries),
            transit_links=tuple(links),
            consumption_histories=tuple(
                h for h in histories if h.medicine_id in {m.medicine_id for m in medicines[:4]}
            ),
            safety_stock_overrides=tuple(
                SafetyStockOverride(
                    facility_id="FAC-01",
                    medicine_id=m.medicine_id,
                    safety_stock_units=40,
                )
                for m in medicines[:4]
            ),
        )
    )

    return NetworkAnalysisSnapshot(
        metadata=make_metadata(snapshot_id="NETSNAP-REGIONAL", as_of_date=as_of_date),
        facilities=facilities,
        medicines=medicines,
        inventory_observations=tuple(inv_obs),
        consumption_histories=tuple(histories),
        forecasts=tuple(forecasts),
        batches=tuple(batches),
        expiry_summaries=tuple(expiry_summaries),
        transit_links=tuple(links),
        redistribution_summaries=(redist_sum,),
        suppliers=tuple(suppliers),
        supplier_deliveries=tuple(deliveries),
        supplier_shares=tuple(shares),
        inbound_shipments=tuple(inbounds),
        route_disruption_observations=(
            RouteDisruptionObservation(
                observation_id="RDO-1",
                transit_link_id=links[0].link_id,
                disruption_date=as_of_date - datetime.timedelta(days=10),
                route_blocked=True,
                delay_days=2,
                effective_capacity_units=0,
                source_record_id="SRC-RDO-1",
            ),
            RouteDisruptionObservation(
                observation_id="RDO-2",
                transit_link_id=links[0].link_id,
                disruption_date=as_of_date - datetime.timedelta(days=3),
                route_blocked=True,
                delay_days=3,
                effective_capacity_units=0,
                source_record_id="SRC-RDO-2",
            ),
        ),
        workflow_events=(
            SanitisedWorkflowEvent(
                event_id="WF-EVT-1",
                workflow_id="WF-1",
                recommendation_type="TRANSFER",
                facility_id="FAC-01",
                to_facility_id="FAC-03",
                medicine_id="MED-01",
                action="TRANSFER_APPROVED",
                previous_status="PROPOSED",
                new_status="APPROVED",
                event_date=as_of_date - datetime.timedelta(days=1),
            ),
        ),
    )
