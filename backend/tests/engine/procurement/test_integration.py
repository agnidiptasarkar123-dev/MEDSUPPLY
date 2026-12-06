import datetime

from app.engine.expiry import (
    ExpiryBatch,
    ExpiryInput,
    ExpiryMedicineInfo,
    analyze_facility_medicine_expiry,
)
from app.engine.forecasting import (
    Criticality,
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastInput,
    InventoryBatch,
    MedicineInfo,
    forecast_facility_medicine,
)
from app.engine.procurement import (
    ProcurementAction,
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    SupplierOption,
    extract_proposals_for_facility_medicine,
    plan_network_procurement,
)
from app.engine.redistribution import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    RedistributionInput,
    TransitLink,
    plan_redistribution,
)


def test_end_to_end_pipeline_modules_01_02_03_04() -> None:
    as_of = datetime.date(2026, 4, 1)
    history = tuple(
        DailyConsumptionRecord(
            date=as_of - datetime.timedelta(days=90 - i),
            units_used=12.0 if i % 2 == 0 else 8.0,
        )
        for i in range(90)
    )
    med = ExpiryMedicineInfo(
        medicine_id="MED-AMOX",
        medicine_name="Amoxicillin 500mg",
        unit="capsules",
        criticality=Criticality.ESSENTIAL,
        minimum_remaining_shelf_life_for_transfer=14,
    )
    fc_med = MedicineInfo(
        medicine_id="MED-AMOX",
        medicine_name="Amoxicillin 500mg",
        unit="capsules",
        criticality=Criticality.ESSENTIAL,
    )

    donor_fac = RedistributionFacility(
        facility_id="FAC-DONOR", facility_name="Central Hub", facility_type="warehouse"
    )
    recv_fac = RedistributionFacility(
        facility_id="FAC-RECV", facility_name="Rural Clinic", facility_type="clinic"
    )

    donor_batches = (
        InventoryBatch(
            batch_id="DONOR-SURPLUS",
            quantity=1200,
            expiry_date=as_of + datetime.timedelta(days=50),
        ),
    )
    recv_batches = (
        InventoryBatch(
            batch_id="RECV-LOW",
            quantity=45,
            expiry_date=as_of + datetime.timedelta(days=180),
        ),
    )

    forecast_donor = forecast_facility_medicine(
        ForecastInput(
            facility=FacilityInfo(facility_id="FAC-DONOR", facility_name="Central Hub"),
            medicine=fc_med,
            as_of_date=as_of,
            consumption_history=history,
            inventory_batches=donor_batches,
            forecast_horizon_days=60,
        )
    )
    forecast_recv = forecast_facility_medicine(
        ForecastInput(
            facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
            medicine=fc_med,
            as_of_date=as_of,
            consumption_history=history,
            inventory_batches=recv_batches,
            forecast_horizon_days=60,
        )
    )

    donor_expiry_batches = tuple(
        ExpiryBatch(
            batch_id=b.batch_id,
            facility_id="FAC-DONOR",
            medicine_id="MED-AMOX",
            quantity=b.quantity,
            expiry_date=b.expiry_date,
        )
        for b in donor_batches
    )
    recv_expiry_batches = tuple(
        ExpiryBatch(
            batch_id=b.batch_id,
            facility_id="FAC-RECV",
            medicine_id="MED-AMOX",
            quantity=b.quantity,
            expiry_date=b.expiry_date,
        )
        for b in recv_batches
    )

    expiry_donor = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=donor_fac,
            medicine=med,
            batches=donor_expiry_batches,
            forecast=forecast_donor,
        )
    )
    expiry_recv = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=recv_fac,
            medicine=med,
            batches=recv_expiry_batches,
            forecast=forecast_recv,
        )
    )

    redistribution = plan_redistribution(
        RedistributionInput(
            as_of_date=as_of,
            facilities=(donor_fac, recv_fac),
            medicines=(med,),
            batches=donor_expiry_batches + recv_expiry_batches,
            forecasts=(forecast_donor, forecast_recv),
            expiry_summaries=(expiry_donor, expiry_recv),
            transit_links=(
                TransitLink(
                    link_id="LINK-1",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    transit_days=2,
                    max_units=500,
                ),
            ),
            consumption_histories=(
                HistoricalConsumptionSeries(
                    facility_id="FAC-DONOR",
                    medicine_id="MED-AMOX",
                    records=history,
                ),
                HistoricalConsumptionSeries(
                    facility_id="FAC-RECV",
                    medicine_id="MED-AMOX",
                    records=history,
                ),
            ),
        )
    )

    recv_proposals = extract_proposals_for_facility_medicine(
        redistribution_summary=redistribution,
        facility_id="FAC-RECV",
        medicine_id="MED-AMOX",
    )
    assert len(recv_proposals) >= 1

    supplier = SupplierOption(
        supplier_id="SUP-CENTRAL",
        supplier_name="Central Pharma Dist",
        medicine_id="MED-AMOX",
        lead_time_days=4,
        minimum_order_quantity=20,
        order_multiple=10,
        minimum_shelf_life_on_delivery=180,
    )
    cfg = ProcurementConfig(target_cover_days=14)
    procurement_summary = plan_network_procurement(
        ProcurementNetworkInput(
            as_of_date=as_of,
            items=(
                ProcurementFacilityMedicineInput(
                    facility=recv_fac,
                    medicine=med,
                    forecast=forecast_recv,
                    batches=recv_expiry_batches,
                    suppliers=(supplier,),
                    transfer_proposals=recv_proposals,
                    historical_records=history,
                    config=cfg,
                ),
                ProcurementFacilityMedicineInput(
                    facility=donor_fac,
                    medicine=med,
                    forecast=forecast_donor,
                    batches=donor_expiry_batches,
                    suppliers=(supplier,),
                    historical_records=history,
                    config=cfg,
                ),
            ),
        )
    )

    assert procurement_summary.facilities_analysed == 2
    by_fac = {s.facility_id: s for s in procurement_summary.suggestions}
    donor_sug = by_fac["FAC-DONOR"]
    recv_sug = by_fac["FAC-RECV"]

    assert donor_sug.procurement_action == ProcurementAction.NO_ORDER
    assert donor_sug.final_order_quantity == 0
    assert recv_sug.scenarios.pending_proposed_transfer_inbound > 0
    assert (recv_sug.scenarios.committed_order_quantity or 0) > (
        recv_sug.scenarios.conditional_order_quantity or 0
    )
    assert recv_sug.procurement_action == ProcurementAction.REVIEW_TRANSFERS_BEFORE_ORDER
