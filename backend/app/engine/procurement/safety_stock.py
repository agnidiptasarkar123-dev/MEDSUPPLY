import datetime
from collections.abc import Sequence

from app.engine.forecasting.domain import DailyConsumptionRecord
from app.engine.procurement.constants import (
    DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS,
    DEFAULT_SAFETY_STOCK_Z_SCORE,
)
from app.engine.redistribution.domain import SafetyStockOverride, SafetyStockResult
from app.engine.redistribution.safety_stock import calculate_safety_stock


def calculate_procurement_safety_stock(
    *,
    facility_id: str,
    medicine_id: str,
    as_of_date: datetime.date,
    lead_time_days: int,
    historical_records: Sequence[DailyConsumptionRecord] | None,
    z_score: float = DEFAULT_SAFETY_STOCK_Z_SCORE,
    min_observations: int = DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS,
    override: SafetyStockOverride | None = None,
) -> SafetyStockResult:
    """Calculate procurement safety stock by reusing Module 03's historical-variability engine.

    Uses ``SAFETY_STOCK = ceil(z * HISTORICAL_DAILY_DEMAND_STD * sqrt(LEAD_TIME_DAYS))``
    with sample standard deviation (``ddof=1``) of validated historical consumption records.
    Never substitutes Module 01's forecast residual ``demand_std``.

    Args:
        facility_id: Facility identifier.
        medicine_id: Medicine identifier.
        as_of_date: Planning reference date ``D``.
        lead_time_days: Supplier lead time ``L`` in calendar days.
        historical_records: Historical daily consumption observations.
        z_score: Configured service-level factor ``z``.
        min_observations: Minimum required valid observations.
        override: Optional explicit approved ``SafetyStockOverride``.

    Returns:
        Module 03 ``SafetyStockResult``.
    """
    return calculate_safety_stock(
        facility_id=facility_id,
        medicine_id=medicine_id,
        as_of_date=as_of_date,
        historical_records=historical_records,
        z_score=z_score,
        protection_horizon_days=lead_time_days,
        min_observations=min_observations,
        override=override,
    )
