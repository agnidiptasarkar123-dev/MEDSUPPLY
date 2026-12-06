import datetime

from app.engine.forecasting.domain import InventoryBatch
from app.engine.procurement import PostArrivalExpiryRisk, calculate_order_quantity

from tests.engine.procurement.helpers import make_forecast, make_supplier


def test_order_quantity_zero_moq_multiple_and_max_cap() -> None:
    as_of = datetime.date(2026, 4, 1)
    arrival = datetime.date(2026, 4, 6)
    forecast = make_forecast(as_of_date=as_of, daily_demands=[10.0] * 30)
    sup = make_supplier(
        minimum_order_quantity=25,
        order_multiple=10,
        maximum_order_quantity=100,
        minimum_shelf_life_on_delivery=180,
    )

    zero_res = calculate_order_quantity(
        raw_order_quantity=0.0,
        supplier=sup,
        expected_arrival_date=arrival,
        forecast=forecast,
        surviving_batches_at_receipt=(),
    )
    assert zero_res.final_order_quantity == 0
    assert zero_res.moq_enforced is False
    assert zero_res.post_arrival_expiry_risk == PostArrivalExpiryRisk.LOW

    # Need 12 -> rounds to 20 -> MOQ floor in multiples of 10 is 30!
    moq_res = calculate_order_quantity(
        raw_order_quantity=12.0,
        supplier=sup,
        expected_arrival_date=arrival,
        forecast=forecast,
        surviving_batches_at_receipt=(),
    )
    assert moq_res.rounded_after_multiple == 20
    assert moq_res.final_order_quantity == 30
    assert moq_res.moq_enforced is True
    assert moq_res.partial_fulfilment is False

    # Need 135 -> exceeds max 100 -> capped at 100 with partial fulfilment
    cap_res = calculate_order_quantity(
        raw_order_quantity=135.0,
        supplier=sup,
        expected_arrival_date=arrival,
        forecast=forecast,
        surviving_batches_at_receipt=(),
    )
    assert cap_res.final_order_quantity == 100
    assert cap_res.partial_fulfilment is True
    assert cap_res.uncovered_quantity == 35.0

    # Max cap incompatible with MOQ in multiples (max=25, mult=10 -> capped=20 < MOQ=25 -> 0)
    impossible_sup = make_supplier(
        minimum_order_quantity=25,
        order_multiple=10,
        maximum_order_quantity=25,
    )
    imp_res = calculate_order_quantity(
        raw_order_quantity=40.0,
        supplier=impossible_sup,
        expected_arrival_date=arrival,
        forecast=forecast,
        surviving_batches_at_receipt=(),
    )
    assert imp_res.final_order_quantity == 0
    assert imp_res.partial_fulfilment is True
    assert imp_res.uncovered_quantity == 40.0


def test_post_arrival_expiry_risk_classifications() -> None:
    as_of = datetime.date(2026, 4, 1)
    arrival = datetime.date(2026, 4, 6)
    forecast = make_forecast(as_of_date=as_of, daily_demands=[10.0] * 30)

    # Missing minimum_shelf_life_on_delivery -> UNKNOWN
    sup_unknown = make_supplier(minimum_shelf_life_on_delivery=None)
    res_unknown = calculate_order_quantity(
        raw_order_quantity=40.0,
        supplier=sup_unknown,
        expected_arrival_date=arrival,
        forecast=forecast,
        surviving_batches_at_receipt=(),
    )
    assert res_unknown.post_arrival_expiry_risk == PostArrivalExpiryRisk.UNKNOWN

    # Forecast ends before arrival -> UNKNOWN
    short_forecast = make_forecast(as_of_date=as_of, daily_demands=[10.0] * 3)
    res_short = calculate_order_quantity(
        raw_order_quantity=40.0,
        supplier=make_supplier(minimum_shelf_life_on_delivery=20),
        expected_arrival_date=arrival,
        forecast=short_forecast,
        surviving_batches_at_receipt=(),
    )
    assert res_short.post_arrival_expiry_risk == PostArrivalExpiryRisk.UNKNOWN

    # Short shelf life (5d) + large order (100 units vs 50 demand over 5d) -> HIGH wastage (50%)
    sup_short_shelf = make_supplier(minimum_shelf_life_on_delivery=4, order_multiple=10)
    res_high = calculate_order_quantity(
        raw_order_quantity=100.0,
        supplier=sup_short_shelf,
        expected_arrival_date=arrival,
        forecast=forecast,
        surviving_batches_at_receipt=(),
    )
    assert res_high.post_arrival_expiry_risk == PostArrivalExpiryRisk.HIGH

    # Moderate shelf life where partial wastage occurs (< 25%) -> MEDIUM
    # Order 60 units expiring 4 days after arrival (5 days of consumption = 50 -> 10 wasted = 16.7%)
    res_medium = calculate_order_quantity(
        raw_order_quantity=55.0,
        supplier=sup_short_shelf,
        expected_arrival_date=arrival,
        forecast=forecast,
        surviving_batches_at_receipt=(
            InventoryBatch(batch_id="OLD", quantity=0, expiry_date=datetime.date(2026, 4, 20)),
        ),
    )
    assert res_medium.final_order_quantity == 60
    assert res_medium.post_arrival_expiry_risk == PostArrivalExpiryRisk.MEDIUM
