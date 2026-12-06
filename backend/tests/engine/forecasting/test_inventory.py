import datetime

import pytest
from app.engine.forecasting.domain import InventoryBatch
from app.engine.forecasting.inventory import calculate_usable_stock, summarize_inventory
from app.engine.forecasting.validation import ForecastValidationError


def test_empty_batches_returns_zero():
    as_of = datetime.date(2026, 4, 1)
    assert calculate_usable_stock([], as_of) == 0
    summary = summarize_inventory([], as_of)
    assert summary.usable_stock == 0
    assert summary.expired_stock == 0
    assert summary.total_batch_count == 0


def test_excludes_expired_and_includes_same_day_expiry():
    as_of = datetime.date(2026, 4, 1)
    batches = [
        InventoryBatch(batch_id="EXP-1", quantity=50, expiry_date=datetime.date(2026, 3, 31)),
        InventoryBatch(batch_id="EXP-ZERO", quantity=0, expiry_date=datetime.date(2026, 3, 31)),
        InventoryBatch(batch_id="SAME-DAY", quantity=25, expiry_date=datetime.date(2026, 4, 1)),
        InventoryBatch(batch_id="FUTURE", quantity=75, expiry_date=datetime.date(2026, 6, 1)),
        InventoryBatch(batch_id="ZERO", quantity=0, expiry_date=datetime.date(2026, 6, 1)),
    ]
    snapshot = list(batches)
    summary = summarize_inventory(batches, as_of)
    assert summary.usable_stock == 100
    assert summary.expired_stock == 50
    assert summary.usable_batch_count == 3
    assert summary.expired_batch_count == 1
    assert summary.total_batch_count == 5
    assert calculate_usable_stock(batches, as_of) == 100
    assert batches == snapshot


def test_inventory_rejects_invalid_raw_batch():
    class BadBatch:
        batch_id = "BAD"
        quantity = -5
        expiry_date = datetime.date(2026, 5, 1)

    with pytest.raises(ForecastValidationError):
        calculate_usable_stock([BadBatch()], datetime.date(2026, 4, 1))  # type: ignore[list-item]
