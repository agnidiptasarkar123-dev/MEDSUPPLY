from app.engine.expiry.constants import (
    INVENTORY_CONSERVATION_TOLERANCE,
    MIN_POSITIVE_WASTAGE_THRESHOLD,
)
from app.engine.expiry.domain import FEFOProjection
from app.engine.expiry.validation import ExpiryInvariantError


def verify_inventory_conservation(
    projection: FEFOProjection,
    tolerance: float = INVENTORY_CONSERVATION_TOLERANCE,
) -> None:
    """Verify exact inventory conservation across opening, consumed, wasted, and closing stock.

    Enforces:
        ``OPENING_USABLE_INVENTORY = CONSUMPTION + WASTAGE + CLOSING_USABLE_INVENTORY``
    and checks non-negativity of all inventory components as well as batch sum consistency.

    Args:
        projection: Completed ``FEFOProjection`` simulation output.
        tolerance: Maximum permitted floating-point discrepancy.

    Raises:
        ExpiryInvariantError: If conservation or batch aggregation invariants fail.
    """
    if (
        projection.total_projected_consumption < -tolerance
        or projection.total_projected_wastage < -tolerance
        or projection.closing_usable_inventory < -tolerance
    ):
        raise ExpiryInvariantError("Negative inventory balance detected during FEFO simulation.")

    accounted = (
        projection.total_projected_consumption
        + projection.total_projected_wastage
        + projection.closing_usable_inventory
    )
    discrepancy = abs(float(projection.opening_usable_inventory) - accounted)
    if discrepancy > tolerance:
        raise ExpiryInvariantError(
            f"Inventory conservation failed: opening={projection.opening_usable_inventory}, "
            f"consumed+wasted+closing={accounted:.8f}, discrepancy={discrepancy:.8e}."
        )

    batch_wastage_sum = sum(
        outcome.projected_wastage
        for outcome in projection.batch_outcomes
        if not outcome.is_already_expired
    )
    if abs(batch_wastage_sum - projection.total_projected_wastage) > tolerance:
        raise ExpiryInvariantError(
            f"Batch wastage sum ({batch_wastage_sum:.8f}) does not equal "
            f"total_projected_wastage ({projection.total_projected_wastage:.8f})."
        )


def calculate_batch_wastage_percentage(
    projected_wastage: float | None,
    original_quantity: int,
) -> float | None:
    """Calculate projected wastage as a percentage of original batch quantity.

    Returns ``None`` safely when ``projected_wastage is None`` or ``original_quantity <= 0``.

    Args:
        projected_wastage: Expected remaining units at batch expiry, or ``None``.
        original_quantity: Initial integer batch quantity.

    Returns:
        Percentage in ``[0.0, 100.0]``, or ``None`` if undefined.
    """
    if projected_wastage is None or original_quantity <= 0:
        return None
    if projected_wastage <= MIN_POSITIVE_WASTAGE_THRESHOLD:
        return 0.0
    return (projected_wastage / float(original_quantity)) * 100.0


def calculate_wastage_rate(
    total_projected_wastage: float | None,
    opening_usable_inventory: int,
) -> float | None:
    """Calculate aggregate wastage rate ``TOTAL_PROJECTED_WASTAGE / OPENING_USABLE_INVENTORY``.

    Returns ``None`` safely when opening usable inventory is zero or projection is unavailable.

    Args:
        total_projected_wastage: Sum of projected wastage across usable batches.
        opening_usable_inventory: Opening usable integer stock at ``as_of_date``.

    Returns:
        Ratio in ``[0.0, 1.0]``, or ``None`` when denominator is zero or wastage is unknown.
    """
    if total_projected_wastage is None or opening_usable_inventory <= 0:
        return None
    if total_projected_wastage <= MIN_POSITIVE_WASTAGE_THRESHOLD:
        return 0.0
    return total_projected_wastage / float(opening_usable_inventory)
