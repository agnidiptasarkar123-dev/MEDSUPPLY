import datetime
import math
from collections.abc import Sequence

from app.engine.expiry.fefo import simulate_fefo
from app.engine.forecasting.domain import ForecastResponse, InventoryBatch
from app.engine.procurement.constants import (
    CONSERVATION_TOLERANCE,
    MIN_POSITIVE_NEED,
    ORDER_ROUNDING_EPSILON,
)
from app.engine.procurement.domain import (
    OrderQuantityCalculation,
    PostArrivalExpiryRisk,
    SupplierOption,
)

HIGH_POST_ARRIVAL_WASTAGE_RATIO: float = 0.25


def evaluate_post_arrival_expiry_risk(
    *,
    final_order_quantity: int,
    supplier: SupplierOption,
    expected_arrival_date: datetime.date,
    forecast: ForecastResponse,
    surviving_batches_at_receipt: Sequence[InventoryBatch],
) -> tuple[PostArrivalExpiryRisk, tuple[str, ...]]:
    """Simulate FEFO consumption after receipt to detect post-arrival expiry risk."""
    if final_order_quantity <= 0:
        return PostArrivalExpiryRisk.LOW, ()

    if supplier.minimum_shelf_life_on_delivery is None:
        return (
            PostArrivalExpiryRisk.UNKNOWN,
            (
                f"Supplier {supplier.supplier_id!r} omits minimum_shelf_life_on_delivery; "
                "post-arrival expiry risk is UNKNOWN.",
            ),
        )

    order_expiry_date = expected_arrival_date + datetime.timedelta(
        days=supplier.minimum_shelf_life_on_delivery
    )
    post_arrival_forecasts = [
        point
        for point in forecast.daily_forecasts
        if expected_arrival_date <= point.forecast_date <= order_expiry_date
    ]
    if not post_arrival_forecasts:
        return (
            PostArrivalExpiryRisk.UNKNOWN,
            (
                f"Forecast horizon ends before arrival {expected_arrival_date.isoformat()}; "
                "post-arrival expiry risk is UNKNOWN.",
            ),
        )

    forecast_end = post_arrival_forecasts[-1].forecast_date
    ordered_batch_id = f"PROPOSED-ORDER-{supplier.supplier_id}"
    combined_batches = [
        InventoryBatch(
            batch_id=batch.batch_id,
            quantity=batch.quantity,
            expiry_date=batch.expiry_date,
        )
        for batch in surviving_batches_at_receipt
        if batch.quantity > 0 and batch.expiry_date >= expected_arrival_date
    ]
    combined_batches.append(
        InventoryBatch(
            batch_id=ordered_batch_id,
            quantity=final_order_quantity,
            expiry_date=order_expiry_date,
        )
    )

    fefo_result = simulate_fefo(
        batches=combined_batches,
        daily_forecasts=post_arrival_forecasts,
        as_of_date=expected_arrival_date,
        simulation_end_date=forecast_end,
    )

    ordered_outcome = next(b for b in fefo_result.batch_outcomes if b.batch_id == ordered_batch_id)
    if forecast_end >= order_expiry_date:
        projected_wasted = max(
            ordered_outcome.projected_wastage,
            ordered_outcome.closing_usable_quantity,
        )
    else:
        avg_daily_demand = sum(p.predicted_units for p in post_arrival_forecasts) / len(
            post_arrival_forecasts
        )
        remaining_shelf_days = (order_expiry_date - forecast_end).days
        projected_wasted = max(
            0.0,
            ordered_outcome.closing_usable_quantity - avg_daily_demand * remaining_shelf_days,
        )

    wastage_ratio = projected_wasted / final_order_quantity
    if wastage_ratio >= HIGH_POST_ARRIVAL_WASTAGE_RATIO:
        return (
            PostArrivalExpiryRisk.HIGH,
            (
                f"Ordered lot ({final_order_quantity} units, shelf life "
                f"{supplier.minimum_shelf_life_on_delivery}d) projects ~{projected_wasted:.1f} "
                f"wasted units ({wastage_ratio:.0%}) by {order_expiry_date.isoformat()} FEFO.",
            ),
        )
    if projected_wasted > CONSERVATION_TOLERANCE:
        return (
            PostArrivalExpiryRisk.MEDIUM,
            (
                f"Ordered lot ({final_order_quantity} units, shelf life "
                f"{supplier.minimum_shelf_life_on_delivery}d) projects ~{projected_wasted:.1f} "
                f"wasted units ({wastage_ratio:.0%}) by {order_expiry_date.isoformat()} FEFO.",
            ),
        )
    return PostArrivalExpiryRisk.LOW, ()


def calculate_order_quantity(
    *,
    raw_order_quantity: float,
    supplier: SupplierOption,
    expected_arrival_date: datetime.date,
    forecast: ForecastResponse,
    surviving_batches_at_receipt: Sequence[InventoryBatch],
) -> OrderQuantityCalculation:
    """Apply order multiples, MOQ, max cap, and post-arrival FEFO expiry checks."""
    if raw_order_quantity <= MIN_POSITIVE_NEED:
        return OrderQuantityCalculation(
            raw_order_quantity=0.0,
            rounded_after_multiple=0,
            final_order_quantity=0,
            uncovered_quantity=0.0,
            partial_fulfilment=False,
            moq_enforced=False,
            surplus_over_raw=0.0,
            post_arrival_expiry_risk=PostArrivalExpiryRisk.LOW,
            warnings=(),
        )

    multiple = supplier.order_multiple
    adjusted_need = max(0.0, raw_order_quantity - ORDER_ROUNDING_EPSILON)
    rounded_after_multiple = math.ceil(adjusted_need / multiple) * multiple
    moq_multiple_floor = math.ceil(supplier.minimum_order_quantity / multiple) * multiple
    moq_enforced = moq_multiple_floor > rounded_after_multiple
    candidate = max(rounded_after_multiple, moq_multiple_floor)

    warnings: list[str] = []
    partial_fulfilment = False
    if supplier.maximum_order_quantity is not None and candidate > supplier.maximum_order_quantity:
        partial_fulfilment = True
        capped = (supplier.maximum_order_quantity // multiple) * multiple
        if capped < supplier.minimum_order_quantity:
            final_order_quantity = 0
            moq_enforced = False
            warnings.append(
                f"Supplier {supplier.supplier_id!r} maximum_order_quantity="
                f"{supplier.maximum_order_quantity} cannot satisfy minimum_order_quantity="
                f"{supplier.minimum_order_quantity} in multiples of {multiple}; feasible order=0."
            )
        else:
            final_order_quantity = capped
            warnings.append(
                f"Order capped at {final_order_quantity} units due to supplier "
                f"maximum_order_quantity={supplier.maximum_order_quantity}."
            )
        uncovered_quantity = max(0.0, raw_order_quantity - final_order_quantity)
        surplus_over_raw = max(0.0, float(final_order_quantity) - raw_order_quantity)
    else:
        final_order_quantity = candidate
        uncovered_quantity = 0.0
        surplus_over_raw = max(0.0, float(final_order_quantity) - raw_order_quantity)

    expiry_risk, expiry_warnings = evaluate_post_arrival_expiry_risk(
        final_order_quantity=final_order_quantity,
        supplier=supplier,
        expected_arrival_date=expected_arrival_date,
        forecast=forecast,
        surviving_batches_at_receipt=surviving_batches_at_receipt,
    )
    warnings.extend(expiry_warnings)

    return OrderQuantityCalculation(
        raw_order_quantity=raw_order_quantity,
        rounded_after_multiple=rounded_after_multiple,
        final_order_quantity=final_order_quantity,
        uncovered_quantity=uncovered_quantity,
        partial_fulfilment=partial_fulfilment,
        moq_enforced=moq_enforced,
        surplus_over_raw=surplus_over_raw,
        post_arrival_expiry_risk=expiry_risk,
        warnings=tuple(warnings),
    )
