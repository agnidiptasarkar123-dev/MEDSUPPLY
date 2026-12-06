import datetime
import math
import statistics

from app.engine.procurement import calculate_procurement_safety_stock
from app.engine.redistribution.domain import SafetyStockOverride, SafetyStockStatus

from tests.engine.procurement.helpers import make_history


def test_safety_stock_uses_historical_ddof1_std_never_forecast_residual() -> None:
    as_of = datetime.date(2026, 4, 1)
    values = [8.0, 12.0] * 15  # 30 days
    history = make_history(as_of_date=as_of, values=values)

    result = calculate_procurement_safety_stock(
        facility_id="FAC-1",
        medicine_id="MED-1",
        as_of_date=as_of,
        lead_time_days=4,
        historical_records=history,
        z_score=1.645,
        min_observations=28,
    )
    expected_std = statistics.stdev(values)
    expected_units = math.ceil(1.645 * expected_std * math.sqrt(4))

    assert result.status == SafetyStockStatus.CALCULATED
    assert result.safety_stock_units == expected_units


def test_safety_stock_insufficient_history_returns_unknown_without_fabrication() -> None:
    as_of = datetime.date(2026, 4, 1)
    short_history = make_history(as_of_date=as_of, values=[10.0] * 10)

    result = calculate_procurement_safety_stock(
        facility_id="FAC-1",
        medicine_id="MED-1",
        as_of_date=as_of,
        lead_time_days=4,
        historical_records=short_history,
        min_observations=28,
    )
    assert result.status == SafetyStockStatus.UNKNOWN
    assert result.safety_stock_units is None


def test_safety_stock_override_takes_precedence() -> None:
    as_of = datetime.date(2026, 4, 1)
    result = calculate_procurement_safety_stock(
        facility_id="FAC-1",
        medicine_id="MED-1",
        as_of_date=as_of,
        lead_time_days=4,
        historical_records=(),
        override=SafetyStockOverride(
            facility_id="FAC-1", medicine_id="MED-1", safety_stock_units=42
        ),
    )
    assert result.status == SafetyStockStatus.OVERRIDE
    assert result.safety_stock_units == 42
