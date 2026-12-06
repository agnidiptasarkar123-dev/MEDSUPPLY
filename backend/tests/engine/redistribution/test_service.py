import datetime
from dataclasses import dataclass

from app.engine.expiry import ExpiryBatch
from app.engine.redistribution import (
    ConfirmedInboundShipment,
    RedistributionFacility,
    RedistributionInput,
    SafetyStockOverride,
    TransitLink,
    plan_redistribution,
)

from tests.engine.redistribution.helpers import (
    make_expiry_summary,
    make_facility,
    make_forecast,
    make_medicine,
)


def test_plan_redistribution_shuffling_determinism_and_reconciliation():
    as_of = datetime.date(2026, 4, 1)
    med = make_medicine("M1")
    f_rec = make_facility("REC")
    f_don = make_facility("DON")
    f_extra = make_facility("EXTRA")  # Forecast without expiry summary exercises continue path

    b_rec = ExpiryBatch(
        batch_id="B-REC",
        facility_id="REC",
        medicine_id="M1",
        quantity=20,
        expiry_date=as_of + datetime.timedelta(days=40),
    )
    b_don_exp = ExpiryBatch(
        batch_id="B-DON-EXP",
        facility_id="DON",
        medicine_id="M1",
        quantity=10,
        expiry_date=as_of - datetime.timedelta(days=1),
    )
    b_don_ok = ExpiryBatch(
        batch_id="B-DON-OK",
        facility_id="DON",
        medicine_id="M1",
        quantity=250,
        expiry_date=as_of + datetime.timedelta(days=20),
    )

    fc_rec = make_forecast(
        facility_id="REC",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 31,
    )
    fc_don = make_forecast(
        facility_id="DON",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=250,
        daily_demands=[5.0] * 31,
    )
    fc_extra = make_forecast(
        facility_id="EXTRA",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=100,
        daily_demands=[5.0] * 31,
    )

    exp_rec = make_expiry_summary(facility=f_rec, medicine=med, batches=(b_rec,), forecast=fc_rec)
    exp_don = make_expiry_summary(
        facility=f_don, medicine=med, batches=(b_don_exp, b_don_ok), forecast=fc_don
    )
    link = TransitLink(
        link_id="L1", from_facility_id="DON", to_facility_id="REC", transit_days=1, max_units=200
    )
    ov = SafetyStockOverride(facility_id="DON", medicine_id="M1", safety_stock_units=20)

    req1 = RedistributionInput(
        as_of_date=as_of,
        facilities=(f_rec, f_don, f_extra),
        medicines=(med,),
        batches=(b_rec, b_don_exp, b_don_ok),
        forecasts=(fc_rec, fc_don, fc_extra),
        expiry_summaries=(exp_rec, exp_don),
        transit_links=(link,),
        safety_stock_overrides=(ov,),
    )
    req2 = RedistributionInput(
        as_of_date=as_of,
        facilities=(f_extra, f_don, f_rec),
        medicines=(med,),
        batches=(b_don_ok, b_rec, b_don_exp),
        forecasts=(fc_extra, fc_don, fc_rec),
        expiry_summaries=(exp_don, exp_rec),
        transit_links=(link,),
        safety_stock_overrides=(ov,),
    )

    out1 = plan_redistribution(req1)
    out2 = plan_redistribution(req2)
    assert out1 == out2
    assert out1.proposals_generated == 1
    assert out1.proposed_transfer_units == sum(p.quantity for p in out1.proposals)
    assert out1.projected_wastage_avoided == sum(
        p.projected_wastage_avoided for p in out1.proposals
    )

    req_with_confirmed = req1.model_copy(
        update={
            "confirmed_inbound_shipments": (
                ConfirmedInboundShipment(
                    shipment_id="CONF-1",
                    to_facility_id="REC",
                    medicine_id="M1",
                    quantity=20,
                    arrival_date=as_of + datetime.timedelta(days=1),
                    expiry_date=as_of + datetime.timedelta(days=30),
                ),
            )
        }
    )
    out_conf = plan_redistribution(req_with_confirmed)
    assert out_conf.proposed_transfer_units == out1.proposed_transfer_units - 20


def test_sqlalchemy_orm_attribute_compatibility_redistribution():
    @dataclass
    class OrmFacility:
        facility_id: str
        facility_name: str
        facility_type: str
        transport_capacity: int | None

    @dataclass
    class OrmLink:
        link_id: str
        from_facility_id: str
        to_facility_id: str
        transit_days: int
        max_units: int

    fac = RedistributionFacility.model_validate(OrmFacility("FAC-1", "Hospital A", "hospital", 500))
    lnk = TransitLink.model_validate(OrmLink("L1", "FAC-1", "FAC-2", 2, 100))
    assert fac.facility_type == "hospital"
    assert lnk.transit_days == 2
