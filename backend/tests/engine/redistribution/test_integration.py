import datetime

from app.engine.expiry import ExpiryMedicineInfo
from app.engine.forecasting import (
    Criticality,
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastInput,
    InventoryBatch,
    MedicineInfo,
)
from app.engine.redistribution import (
    RedistributionFacility,
    TransitLink,
    plan_redistribution_from_forecast_inputs,
)


def test_end_to_end_module_01_02_03_pipeline():
    as_of = datetime.date(2026, 4, 1)
    start = as_of - datetime.timedelta(days=90)

    def _history(daily: float) -> tuple[DailyConsumptionRecord, ...]:
        return tuple(
            DailyConsumptionRecord(
                date=start + datetime.timedelta(days=i),
                units_used=daily + (1.0 if i % 2 == 0 else -1.0),
            )
            for i in range(90)
        )

    f_rec = RedistributionFacility(
        facility_id="FAC-REC", facility_name="Rural Clinic", facility_type="phc"
    )
    f_don = RedistributionFacility(
        facility_id="FAC-DON", facility_name="District Store", facility_type="warehouse"
    )
    med_base = MedicineInfo(
        medicine_id="MED-AMOX",
        medicine_name="Amoxicillin 500mg",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
    )
    med_exp = ExpiryMedicineInfo(
        medicine_id="MED-AMOX",
        medicine_name="Amoxicillin 500mg",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        minimum_remaining_shelf_life_for_transfer=14,
    )

    fi_rec = ForecastInput(
        facility=FacilityInfo(facility_id="FAC-REC", facility_name="Rural Clinic"),
        medicine=med_base,
        as_of_date=as_of,
        consumption_history=_history(12.0),
        inventory_batches=(
            InventoryBatch(
                batch_id="REC-B1",
                quantity=24,  # 2 days cover -> CRITICAL
                expiry_date=as_of + datetime.timedelta(days=30),
            ),
        ),
    )
    fi_don = ForecastInput(
        facility=FacilityInfo(facility_id="FAC-DON", facility_name="District Store"),
        medicine=med_base,
        as_of_date=as_of,
        consumption_history=_history(5.0),
        inventory_batches=(
            InventoryBatch(
                batch_id="DON-B1",
                quantity=220,  # Excess expires in 20 days -> REVIEW_TRANSFER_OUT candidate
                expiry_date=as_of + datetime.timedelta(days=20),
            ),
        ),
    )

    summary = plan_redistribution_from_forecast_inputs(
        forecast_inputs=(fi_rec, fi_don),
        facilities=(f_rec, f_don),
        medicines=(med_exp,),
        transit_links=(
            TransitLink(
                link_id="L-DR",
                from_facility_id="FAC-DON",
                to_facility_id="FAC-REC",
                transit_days=1,
                max_units=200,
            ),
        ),
    )
    assert summary.facilities_analysed == 2
    assert summary.medicines_analysed == 1
    assert summary.receivers_identified == 1
    assert summary.donor_facilities_identified == 1
    assert summary.proposals_generated == 1
    prop = summary.proposals[0]
    assert prop.from_facility_id == "FAC-DON"
    assert prop.to_facility_id == "FAC-REC"
    assert prop.quantity > 0
    assert prop.projected_wastage_avoided > 0.0
    assert prop.reason_trace.proposal_id == prop.proposal_id
