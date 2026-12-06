import datetime

import pytest
from app.engine.expiry import ExpiryBatch
from app.engine.redistribution import (
    ConfirmedInboundShipment,
    RedistributionConfig,
    RedistributionFacility,
    RedistributionInput,
    RedistributionValidationError,
    SafetyStockOverride,
    TransitLink,
    validate_forecast_window_coverage,
    validate_non_negative_finite_z,
    validate_positive_int,
    validate_unique_identifiers,
)
from pydantic import ValidationError

from tests.engine.redistribution.helpers import (
    make_expiry_summary,
    make_facility,
    make_forecast,
    make_history_series,
    make_medicine,
)


def test_primitive_and_config_validators():
    assert validate_positive_int(5, "x") == 5
    with pytest.raises(RedistributionValidationError):
        validate_positive_int(0, "x")

    assert validate_non_negative_finite_z(0.0, "z") == 0.0
    for bad in [-0.1, True, float("nan"), "1.5"]:
        with pytest.raises(RedistributionValidationError):
            validate_non_negative_finite_z(bad, "z")

    validate_unique_identifiers(["A", "B"], "id")
    with pytest.raises(RedistributionValidationError, match="Duplicate id"):
        validate_unique_identifiers(["A", "A"], "id")

    fac = RedistributionFacility(
        facility_id="F1", facility_name="F1", facility_type="hospital", transport_capacity=100
    )
    assert fac.transport_capacity == 100
    fac_none = RedistributionFacility(
        facility_id="F1", facility_name="F1", facility_type="hospital", transport_capacity=None
    )
    assert fac_none.transport_capacity is None
    with pytest.raises(ValidationError):
        RedistributionFacility(facility_id="F1", facility_name="F1", transport_capacity=-1)

    with pytest.raises(ValidationError):
        TransitLink(
            link_id="L1", from_facility_id="F1", to_facility_id="F1", transit_days=1, max_units=10
        )

    for kwargs in [
        {"target_cover_days": 400},
        {"min_safety_stock_observations": 1},
        {"max_proposals": 0},
    ]:
        with pytest.raises(ValidationError):
            RedistributionConfig(**kwargs)
    cfg_min_obs = RedistributionConfig(min_safety_stock_observations=2, max_proposals=5)
    assert cfg_min_obs.min_safety_stock_observations == 2


def test_validate_forecast_window_coverage_boundary():
    as_of = datetime.date(2026, 4, 1)
    f = make_forecast(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=10,
        daily_demands=[5.0] * 5,
    )
    assert (
        validate_forecast_window_coverage(
            f.daily_forecasts, start_date=as_of, end_date=as_of + datetime.timedelta(days=4)
        )
        is True
    )
    assert (
        validate_forecast_window_coverage(
            f.daily_forecasts, start_date=as_of, end_date=as_of + datetime.timedelta(days=5)
        )
        is False
    )
    with pytest.raises(RedistributionValidationError):
        validate_forecast_window_coverage(
            f.daily_forecasts, start_date=as_of, end_date=as_of - datetime.timedelta(days=1)
        )


def test_redistribution_input_rejects_inconsistent_regional_snapshots():
    as_of = datetime.date(2026, 4, 1)
    f1 = make_facility("F1")
    f2 = make_facility("F2")
    m1 = make_medicine("M1")
    b1 = ExpiryBatch(
        batch_id="B1",
        facility_id="F1",
        medicine_id="M1",
        quantity=100,
        expiry_date=as_of + datetime.timedelta(days=40),
    )
    fc1 = make_forecast(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=100,
        daily_demands=[5.0] * 31,
    )
    exp1 = make_expiry_summary(facility=f1, medicine=m1, batches=(b1,), forecast=fc1)

    # Unknown batch facility / medicine
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1, f2),
            medicines=(m1,),
            batches=(
                ExpiryBatch(
                    batch_id="BX",
                    facility_id="UNKNOWN",
                    medicine_id="M1",
                    quantity=10,
                    expiry_date=as_of + datetime.timedelta(days=10),
                ),
            ),
        )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1, f2),
            medicines=(m1,),
            batches=(
                ExpiryBatch(
                    batch_id="BX",
                    facility_id="F1",
                    medicine_id="UNKNOWN",
                    quantity=10,
                    expiry_date=as_of + datetime.timedelta(days=10),
                ),
            ),
        )

    # Forecast unknown fac / unknown med / wrong date / duplicate pair
    bad_fc_date = make_forecast(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of + datetime.timedelta(days=1),
        usable_stock=100,
        daily_demands=[5.0] * 31,
    )
    for bad_fc_list in [
        (
            make_forecast(
                facility_id="NOPE",
                medicine_id="M1",
                as_of_date=as_of,
                usable_stock=10,
                daily_demands=[5.0] * 31,
            ),
        ),
        (
            make_forecast(
                facility_id="F1",
                medicine_id="NOPE",
                as_of_date=as_of,
                usable_stock=10,
                daily_demands=[5.0] * 31,
            ),
        ),
        (bad_fc_date,),
        (fc1, fc1),
    ]:
        with pytest.raises(ValidationError):
            RedistributionInput(
                as_of_date=as_of,
                facilities=(f1, f2),
                medicines=(m1,),
                forecasts=bad_fc_list,
            )

    # Expiry summary mismatches
    fc_other_fac = make_forecast(
        facility_id="F2",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=0,
        daily_demands=[5.0] * 31,
    )
    exp_mismatch_stock = make_expiry_summary(
        facility=f2, medicine=m1, batches=(), forecast=fc_other_fac
    )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1,),
            medicines=(m1,),
            expiry_summaries=(exp_mismatch_stock,),
        )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1, f2),
            medicines=(make_medicine("M2"),),
            expiry_summaries=(exp1,),
        )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of + datetime.timedelta(days=1),
            facilities=(f1, f2),
            medicines=(m1,),
            batches=(b1,),
            expiry_summaries=(exp1,),
        )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1, f2),
            medicines=(m1,),
            batches=(b1,),
            expiry_summaries=(exp1, exp1),
        )
    # Stock / expired / batch_id mismatch vs snapshot
    b_diff_qty = ExpiryBatch(
        batch_id="B1",
        facility_id="F1",
        medicine_id="M1",
        quantity=99,
        expiry_date=as_of + datetime.timedelta(days=40),
    )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1, f2),
            medicines=(m1,),
            batches=(b_diff_qty,),
            expiry_summaries=(exp1,),
        )
    b_extra_exp = ExpiryBatch(
        batch_id="B-EXP-EXTRA",
        facility_id="F1",
        medicine_id="M1",
        quantity=10,
        expiry_date=as_of - datetime.timedelta(days=1),
    )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1, f2),
            medicines=(m1,),
            batches=(b1, b_extra_exp),
            expiry_summaries=(exp1,),
        )
    b_split = (
        ExpiryBatch(
            batch_id="B1-A",
            facility_id="F1",
            medicine_id="M1",
            quantity=50,
            expiry_date=as_of + datetime.timedelta(days=40),
        ),
        ExpiryBatch(
            batch_id="B1-B",
            facility_id="F1",
            medicine_id="M1",
            quantity=50,
            expiry_date=as_of + datetime.timedelta(days=40),
        ),
    )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1, f2),
            medicines=(m1,),
            batches=b_split,
            expiry_summaries=(exp1,),
        )

    # TransitLink unknown origin/dest & duplicate directed edge
    for bad_links in [
        (
            TransitLink(
                link_id="L1",
                from_facility_id="NOPE",
                to_facility_id="F2",
                transit_days=1,
                max_units=10,
            ),
        ),
        (
            TransitLink(
                link_id="L1",
                from_facility_id="F1",
                to_facility_id="NOPE",
                transit_days=1,
                max_units=10,
            ),
        ),
        (
            TransitLink(
                link_id="L1",
                from_facility_id="F1",
                to_facility_id="F2",
                transit_days=1,
                max_units=10,
            ),
            TransitLink(
                link_id="L2",
                from_facility_id="F1",
                to_facility_id="F2",
                transit_days=2,
                max_units=10,
            ),
        ),
    ]:
        with pytest.raises(ValidationError):
            RedistributionInput(
                as_of_date=as_of,
                facilities=(f1, f2),
                medicines=(m1,),
                transit_links=bad_links,
            )

    # Histories, overrides, confirmed inbound errors
    h1 = make_history_series(
        facility_id="F1", medicine_id="M1", as_of_date=as_of, values=[5.0] * 30
    )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1,),
            medicines=(m1,),
            consumption_histories=(
                make_history_series(
                    facility_id="NOPE", medicine_id="M1", as_of_date=as_of, values=[5.0]
                ),
            ),
        )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1,),
            medicines=(m1,),
            consumption_histories=(h1, h1),
        )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1,),
            medicines=(m1,),
            safety_stock_overrides=(
                SafetyStockOverride(facility_id="NOPE", medicine_id="M1", safety_stock_units=5),
            ),
        )
    ov = SafetyStockOverride(facility_id="F1", medicine_id="M1", safety_stock_units=5)
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1,),
            medicines=(m1,),
            safety_stock_overrides=(ov, ov),
        )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1,),
            medicines=(m1,),
            confirmed_inbound_shipments=(
                ConfirmedInboundShipment(
                    shipment_id="S1",
                    to_facility_id="NOPE",
                    medicine_id="M1",
                    quantity=10,
                    arrival_date=as_of + datetime.timedelta(days=1),
                    expiry_date=as_of + datetime.timedelta(days=20),
                ),
            ),
        )
    with pytest.raises(ValidationError):
        RedistributionInput(
            as_of_date=as_of,
            facilities=(f1,),
            medicines=(m1,),
            confirmed_inbound_shipments=(
                ConfirmedInboundShipment(
                    shipment_id="S1",
                    to_facility_id="F1",
                    medicine_id="M1",
                    quantity=10,
                    arrival_date=as_of - datetime.timedelta(days=1),
                    expiry_date=as_of + datetime.timedelta(days=20),
                ),
            ),
        )
    valid_with_inbound = RedistributionInput(
        as_of_date=as_of,
        facilities=(f1,),
        medicines=(m1,),
        confirmed_inbound_shipments=(
            ConfirmedInboundShipment(
                shipment_id="S-OK",
                to_facility_id="F1",
                medicine_id="M1",
                quantity=10,
                arrival_date=as_of + datetime.timedelta(days=1),
                expiry_date=as_of + datetime.timedelta(days=20),
            ),
        ),
    )
    assert len(valid_with_inbound.confirmed_inbound_shipments) == 1
