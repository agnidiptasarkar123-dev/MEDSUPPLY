import datetime

from app.engine.forecasting.domain import InventoryBatch
from app.engine.procurement import InboundStatus, project_stock_at_supplier_arrival

from tests.engine.procurement.helpers import make_forecast, make_shipment


def test_expiry_before_arrival_reduces_surviving_stock_and_triggers_stockout() -> None:
    as_of = datetime.date(2026, 4, 1)
    arrival = datetime.date(2026, 4, 6)  # lead_time = 5 days (Apr 1..Apr 5 consumed)
    forecast = make_forecast(
        as_of_date=as_of,
        usable_stock=120,
        daily_demands=[10.0] * 15,
    )
    batches = (
        InventoryBatch(batch_id="EXP-EARLY", quantity=90, expiry_date=datetime.date(2026, 4, 2)),
        InventoryBatch(batch_id="LONG", quantity=30, expiry_date=datetime.date(2026, 8, 1)),
    )

    # Under FEFO: Apr 1 consumes 10 from EXP-EARLY (80 left). Apr 2 consumes 10 (70 left),
    # then EXP-EARLY expires after Apr 2 -> 70 units wasted! Apr 3 consumes 10 from LONG (20),
    # Apr 4 consumes 10 (10), Apr 5 consumes 10 (0) -> surviving at Apr 6 = 0!
    proj = project_stock_at_supplier_arrival(
        forecast=forecast,
        existing_batches=batches,
        inbound_shipments=(),
        expected_arrival_date=arrival,
    )
    assert proj.projected_stock_at_receipt == 0.0
    assert proj.stockout_before_arrival is False

    # Higher demand (15/day): stock runs out before Apr 6 after early expiry!
    forecast_high = make_forecast(
        as_of_date=as_of,
        usable_stock=120,
        daily_demands=[15.0] * 15,
    )
    proj_high = project_stock_at_supplier_arrival(
        forecast=forecast_high,
        existing_batches=batches,
        inbound_shipments=(),
        expected_arrival_date=arrival,
    )
    assert proj_high.stockout_before_arrival is True
    assert proj_high.uncovered_demand_before_arrival == 15.0


def test_inbound_on_arrival_date_and_reserved_stock_fefo_deduction() -> None:
    as_of = datetime.date(2026, 4, 1)
    arrival = datetime.date(2026, 4, 4)
    forecast = make_forecast(as_of_date=as_of, usable_stock=60, daily_demands=[10.0] * 10)
    batches = (
        InventoryBatch(batch_id="B-SHORT", quantity=25, expiry_date=datetime.date(2026, 4, 10)),
        InventoryBatch(batch_id="B-MID", quantity=20, expiry_date=datetime.date(2026, 6, 1)),
        InventoryBatch(batch_id="B-LONG", quantity=15, expiry_date=datetime.date(2026, 9, 1)),
    )
    shipments = (
        make_shipment(
            inbound_id="ARRIVE-ON-DAY",
            quantity=40,
            expected_arrival_date=arrival,
            status=InboundStatus.CONFIRMED,
        ),
    )

    # Reserve 30 units -> wipes all 25 of B-SHORT and 5 of B-LONG, leaving 30 in B-LONG.
    # Days Apr 1, 2, 3 consume 30 -> 0 left; then ARRIVE-ON-DAY adds 40 on Apr 4.
    proj = project_stock_at_supplier_arrival(
        forecast=forecast,
        existing_batches=batches,
        inbound_shipments=shipments,
        expected_arrival_date=arrival,
        explicitly_reserved_stock=30,
    )
    assert proj.projected_stock_at_receipt == 40.0
    assert proj.stockout_before_arrival is False
