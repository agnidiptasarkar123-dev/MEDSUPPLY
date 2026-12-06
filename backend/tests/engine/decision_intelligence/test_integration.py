import datetime

from app.engine.decision_intelligence import (
    ExpiryExplanationInput,
    ExplanationContext,
    ExplanationDepth,
    ExplanationStatus,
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


def test_full_end_to_end_modules_01_through_05() -> None:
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

    fc_donor = forecast_facility_medicine(
        ForecastInput(
            facility=FacilityInfo(facility_id="FAC-DONOR", facility_name="Central Hub"),
            medicine=fc_med,
            as_of_date=as_of,
            consumption_history=history,
            inventory_batches=donor_batches,
            forecast_horizon_days=60,
        )
    )
    fc_recv = forecast_facility_medicine(
        ForecastInput(
            facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
            medicine=fc_med,
            as_of_date=as_of,
            consumption_history=history,
            inventory_batches=recv_batches,
            forecast_horizon_days=60,
        )
    )

    d_exp_b = (
        ExpiryBatch(
            batch_id="DONOR-SURPLUS",
            facility_id="FAC-DONOR",
            medicine_id="MED-AMOX",
            quantity=1200,
            expiry_date=as_of + datetime.timedelta(days=50),
        ),
    )
    r_exp_b = (
        ExpiryBatch(
            batch_id="RECV-LOW",
            facility_id="FAC-RECV",
            medicine_id="MED-AMOX",
            quantity=45,
            expiry_date=as_of + datetime.timedelta(days=180),
        ),
    )

    exp_donor = analyze_facility_medicine_expiry(
        ExpiryInput(facility=donor_fac, medicine=med, batches=d_exp_b, forecast=fc_donor)
    )
    exp_recv = analyze_facility_medicine_expiry(
        ExpiryInput(facility=recv_fac, medicine=med, batches=r_exp_b, forecast=fc_recv)
    )

    red_sum = plan_redistribution(
        RedistributionInput(
            as_of_date=as_of,
            facilities=(donor_fac, recv_fac),
            medicines=(med,),
            batches=d_exp_b + r_exp_b,
            forecasts=(fc_donor, fc_recv),
            expiry_summaries=(exp_donor, exp_recv),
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
                    facility_id="FAC-DONOR", medicine_id="MED-AMOX", records=history
                ),
                HistoricalConsumptionSeries(
                    facility_id="FAC-RECV", medicine_id="MED-AMOX", records=history
                ),
            ),
        )
    )

    recv_props = extract_proposals_for_facility_medicine(
        redistribution_summary=red_sum, facility_id="FAC-RECV", medicine_id="MED-AMOX"
    )
    sup = SupplierOption(
        supplier_id="SUP-CENTRAL",
        supplier_name="Central Pharma",
        medicine_id="MED-AMOX",
        lead_time_days=4,
        minimum_order_quantity=20,
        order_multiple=10,
        minimum_shelf_life_on_delivery=180,
    )
    proc_sum = plan_network_procurement(
        ProcurementNetworkInput(
            as_of_date=as_of,
            items=(
                ProcurementFacilityMedicineInput(
                    facility=recv_fac,
                    medicine=med,
                    forecast=fc_recv,
                    batches=r_exp_b,
                    suppliers=(sup,),
                    transfer_proposals=recv_props,
                    historical_records=history,
                    config=ProcurementConfig(target_cover_days=14),
                ),
                ProcurementFacilityMedicineInput(
                    facility=donor_fac,
                    medicine=med,
                    forecast=fc_donor,
                    batches=d_exp_b,
                    suppliers=(sup,),
                    historical_records=history,
                    config=ProcurementConfig(target_cover_days=14),
                ),
            ),
        )
    )

    tech_ctx = ExplanationContext(depth=ExplanationDepth.TECHNICAL)
    e_stock = explain_stockout(StockoutExplanationInput(forecast=fc_recv, context=tech_ctx))
    e_exp = explain_batch_expiry(
        ExpiryExplanationInput(
            batch_result=exp_donor.batch_results[0],
            expiry_summary=exp_donor,
            forecast=fc_donor,
            context=tech_ctx,
        )
    )
    e_red = explain_transfer_proposal(
        RedistributionExplanationInput(
            proposal=recv_props[0],
            rejected_candidates=red_sum.rejected_candidates,
            donor_forecast=fc_donor,
            receiver_forecast=fc_recv,
            context=tech_ctx,
        )
    )
    recv_sug = next(s for s in proc_sum.suggestions if s.facility_id == "FAC-RECV")
    e_proc = explain_procurement_suggestion(
        ProcurementExplanationInput(
            suggestion=recv_sug, forecast=fc_recv, transfer_proposals=recv_props, context=tech_ctx
        )
    )
    e_net = explain_network(
        NetworkExplanationInput(
            snapshot_date=as_of,
            redistribution_summary=red_sum,
            procurement_summary=proc_sum,
            forecasts=(fc_donor, fc_recv),
            expiry_summaries=(exp_donor, exp_recv),
            context=tech_ctx,
        )
    )

    for exp in (e_stock, e_exp, e_red, e_proc, e_net):
        assert exp.explanation_status == ExplanationStatus.COMPLETE
        assert len(exp.evidence_facts) >= 5
        assert len(exp.technical_explanation) > 0
