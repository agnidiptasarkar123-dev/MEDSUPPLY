import datetime

import pytest
from app.engine.forecasting.validation import ForecastValidationError
from app.engine.procurement import (
    InboundShipment,
    InboundStatus,
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    ProcurementValidationError,
    SupplierOption,
    validate_lead_time_days,
    validate_max_order_quantity,
    validate_moq,
    validate_order_multiple,
    validate_z_score,
)
from app.engine.redistribution.domain import SafetyStockOverride
from pydantic import ValidationError

from tests.engine.procurement.helpers import (
    make_batch,
    make_facility,
    make_forecast,
    make_medicine,
    make_procurement_input,
    make_shipment,
    make_supplier,
    make_transfer_proposal,
)


def test_primitive_validators_valid_and_invalid() -> None:
    assert validate_lead_time_days(5) == 5
    assert validate_order_multiple(10) == 10
    assert validate_moq(20) == 20
    assert validate_max_order_quantity(None, minimum_order_quantity=10) is None
    assert validate_max_order_quantity(50, minimum_order_quantity=10) == 50
    assert validate_z_score(1.645) == 1.645

    with pytest.raises(ProcurementValidationError):
        validate_lead_time_days(400)
    with pytest.raises(ForecastValidationError):
        validate_lead_time_days(0)
    with pytest.raises(ForecastValidationError):
        validate_order_multiple(True)
    with pytest.raises(ForecastValidationError):
        validate_moq(-1)
    with pytest.raises(ForecastValidationError):
        validate_max_order_quantity(0, minimum_order_quantity=1)
    with pytest.raises(ProcurementValidationError):
        validate_max_order_quantity(5, minimum_order_quantity=10)
    with pytest.raises(ForecastValidationError):
        validate_z_score("bad")
    with pytest.raises(ForecastValidationError):
        validate_z_score(float("nan"))
    with pytest.raises(ForecastValidationError):
        validate_z_score(-0.5)
    with pytest.raises(ForecastValidationError):
        validate_z_score(float("inf"))


def test_supplier_option_field_validation() -> None:
    sup = make_supplier(
        minimum_shelf_life_on_delivery=None,
        maximum_order_quantity=None,
    )
    assert sup.minimum_shelf_life_on_delivery is None

    with pytest.raises(ValidationError):
        SupplierOption(
            supplier_id=" ",
            supplier_name="X",
            medicine_id="M",
            lead_time_days=3,
        )
    with pytest.raises(ValidationError):
        make_supplier(minimum_shelf_life_on_delivery=-1)
    with pytest.raises(ValidationError):
        make_supplier(minimum_order_quantity=100, maximum_order_quantity=50)


def test_inbound_shipment_and_config_validation() -> None:
    with pytest.raises(ValidationError):
        InboundShipment(
            inbound_id="",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=10,
            expected_arrival_date=datetime.date(2026, 4, 5),
            status=InboundStatus.CONFIRMED,
            source_type=make_shipment().source_type,
        )
    none_sl = InboundShipment(
        inbound_id="INB-SL-NONE",
        facility_id="FAC-1",
        medicine_id="MED-1",
        quantity=10,
        expected_arrival_date=datetime.date(2026, 4, 5),
        status=InboundStatus.CONFIRMED,
        source_type=make_shipment().source_type,
        expected_batch_expiry_date=None,
        minimum_shelf_life_on_delivery=None,
    )
    assert none_sl.minimum_shelf_life_on_delivery is None

    no_exp = InboundShipment(
        inbound_id="INB-SL",
        facility_id="FAC-1",
        medicine_id="MED-1",
        quantity=10,
        expected_arrival_date=datetime.date(2026, 4, 5),
        status=InboundStatus.CONFIRMED,
        source_type=make_shipment().source_type,
        expected_batch_expiry_date=None,
        minimum_shelf_life_on_delivery=45,
    )
    assert no_exp.minimum_shelf_life_on_delivery == 45

    with pytest.raises(ValidationError):
        make_shipment(
            expected_arrival_date=datetime.date(2026, 4, 10),
            expected_batch_expiry_date=datetime.date(2026, 4, 5),
        )
    with pytest.raises(ValidationError):
        ProcurementConfig(target_cover_days=400)
    valid_cfg = ProcurementConfig(min_safety_stock_observations=14)
    assert valid_cfg.min_safety_stock_observations == 14
    with pytest.raises(ValidationError):
        ProcurementConfig(min_safety_stock_observations=1)
    with pytest.raises(ValidationError):
        ProcurementConfig(transfer_review_reduction_threshold_units=0)


def test_facility_medicine_input_consistency_guards() -> None:
    as_of = datetime.date(2026, 4, 1)
    base = make_procurement_input(as_of_date=as_of)
    assert base.facility.facility_id == "FAC-1"

    allow_dup = ProcurementFacilityMedicineInput(
        facility=make_facility("FAC-1"),
        medicine=make_medicine("MED-1"),
        forecast=make_forecast(as_of_date=as_of, usable_stock=0),
        suppliers=(make_supplier(supplier_id="SUP-DUP"), make_supplier(supplier_id="SUP-DUP")),
        config=ProcurementConfig(allow_duplicate_supplier_assignments=True),
    )
    assert len(allow_dup.suppliers) == 2

    with pytest.raises(ValidationError):
        ProcurementFacilityMedicineInput(
            facility=make_facility("FAC-1"),
            medicine=make_medicine("MED-1"),
            forecast=make_forecast(facility_id="FAC-2", medicine_id="MED-1", as_of_date=as_of),
        )

    with pytest.raises(ValidationError):
        ProcurementFacilityMedicineInput(
            facility=make_facility("FAC-1"),
            medicine=make_medicine("MED-1"),
            forecast=make_forecast(as_of_date=as_of, usable_stock=10),
            batches=(make_batch(facility_id="FAC-2"),),
        )

    with pytest.raises(ValidationError):
        ProcurementFacilityMedicineInput(
            facility=make_facility("FAC-1"),
            medicine=make_medicine("MED-1"),
            forecast=make_forecast(as_of_date=as_of, usable_stock=0),
            suppliers=(make_supplier(medicine_id="OTHER-MED"),),
        )

    with pytest.raises(ValidationError):
        ProcurementFacilityMedicineInput(
            facility=make_facility("FAC-1"),
            medicine=make_medicine("MED-1"),
            forecast=make_forecast(as_of_date=as_of, usable_stock=0),
            inbound_shipments=(make_shipment(facility_id="FAC-2"),),
        )

    with pytest.raises(ValidationError):
        ProcurementFacilityMedicineInput(
            facility=make_facility("FAC-1"),
            medicine=make_medicine("MED-1"),
            forecast=make_forecast(as_of_date=as_of, usable_stock=0),
            inbound_shipments=(
                make_shipment(expected_arrival_date=as_of - datetime.timedelta(days=1)),
            ),
        )

    with pytest.raises(ValidationError):
        ProcurementFacilityMedicineInput(
            facility=make_facility("FAC-1"),
            medicine=make_medicine("MED-1"),
            forecast=make_forecast(as_of_date=as_of, usable_stock=0),
            transfer_proposals=(make_transfer_proposal(to_facility_id="FAC-OTHER"),),
        )

    with pytest.raises(ValidationError):
        ProcurementFacilityMedicineInput(
            facility=make_facility("FAC-1"),
            medicine=make_medicine("MED-1"),
            forecast=make_forecast(as_of_date=as_of, usable_stock=0),
            safety_stock_override=SafetyStockOverride(
                facility_id="FAC-2", medicine_id="MED-1", safety_stock_units=5
            ),
        )


def test_network_input_consistency_guards() -> None:
    as_of = datetime.date(2026, 4, 1)
    item1 = make_procurement_input(facility_id="FAC-1", medicine_id="MED-1", as_of_date=as_of)
    item_wrong_date = make_procurement_input(
        facility_id="FAC-2",
        medicine_id="MED-1",
        as_of_date=as_of + datetime.timedelta(days=1),
    )

    with pytest.raises(ValidationError):
        ProcurementNetworkInput(as_of_date=as_of, items=(item1, item_wrong_date))

    with pytest.raises(ValidationError):
        ProcurementNetworkInput(as_of_date=as_of, items=(item1, item1))
