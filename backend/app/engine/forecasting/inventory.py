import datetime
from collections.abc import Sequence

from app.engine.forecasting.domain import InventoryBatch, InventorySummary
from app.engine.forecasting.validation import validate_date_value, validate_inventory_batches


def summarize_inventory(
    batches: Sequence[InventoryBatch],
    as_of_date: datetime.date,
) -> InventorySummary:
    """Summarize usable and expired stock across inventory batches as of a reference date.

    Batches with ``expiry_date >= as_of_date`` are usable (inclusive of the expiry date).
    Batches with ``expiry_date < as_of_date`` are expired and excluded from usable stock.
    Input batch records are never modified.

    Args:
        batches: Sequence of inventory batch records.
        as_of_date: Reference date used to determine batch expiry.

    Returns:
        Immutable ``InventorySummary`` with integer stock totals and batch counts.

    Raises:
        ForecastValidationError: If ``as_of_date`` or any batch fails validation.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    validated_batches = validate_inventory_batches(batches)

    usable_stock = 0
    expired_stock = 0
    usable_batch_count = 0
    expired_batch_count = 0

    for batch in validated_batches:
        if batch.expiry_date >= ref_date:
            usable_stock += batch.quantity
            usable_batch_count += 1
        else:
            expired_stock += batch.quantity
            if batch.quantity > 0:
                expired_batch_count += 1

    return InventorySummary(
        usable_stock=usable_stock,
        expired_stock=expired_stock,
        usable_batch_count=usable_batch_count,
        expired_batch_count=expired_batch_count,
        total_batch_count=len(validated_batches),
    )


def calculate_usable_stock(
    batches: Sequence[InventoryBatch],
    as_of_date: datetime.date,
) -> int:
    """Calculate total usable integer units across non-expired inventory batches.

    Formula:
        ``USABLE_STOCK = SUM(quantity of batches whose expiry_date >= as_of_date)``

    Args:
        batches: Sequence of inventory batch records.
        as_of_date: Reference date used to exclude expired batches.

    Returns:
        Non-negative integer count of usable units.

    Raises:
        ForecastValidationError: If ``as_of_date`` or any batch fails validation.
    """
    return summarize_inventory(batches=batches, as_of_date=as_of_date).usable_stock
