import datetime
import math
from collections.abc import Sequence

import numpy as np

from app.engine.forecasting.demand import extract_demand_window
from app.engine.forecasting.domain import DailyConsumptionRecord
from app.engine.redistribution.constants import (
    DEFAULT_DONOR_PROTECTION_HORIZON_DAYS,
    DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS,
    DEFAULT_SAFETY_STOCK_Z_SCORE,
)
from app.engine.redistribution.domain import (
    SafetyStockOverride,
    SafetyStockResult,
    SafetyStockStatus,
)


def calculate_safety_stock(
    *,
    facility_id: str,
    medicine_id: str,
    as_of_date: datetime.date,
    historical_records: Sequence[DailyConsumptionRecord] | None,
    z_score: float = DEFAULT_SAFETY_STOCK_Z_SCORE,
    protection_horizon_days: int = DEFAULT_DONOR_PROTECTION_HORIZON_DAYS,
    min_observations: int = DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS,
    override: SafetyStockOverride | None = None,
) -> SafetyStockResult:
    """Calculate donor physical safety stock from historical daily consumption variability.

    Uses sample standard deviation (``ddof=1``) of validated historical daily consumption
    records rather than Module 01's forecast residual ``demand_std``. Missing calendar days
    are never converted into zero consumption.

    Formula:
        ``SAFETY_STOCK = ceil(z * DAILY_DEMAND_STD * sqrt(PROTECTION_HORIZON_DAYS))``

    Args:
        facility_id: Facility identifier.
        medicine_id: Medicine identifier.
        as_of_date: Planning reference date ``D``.
        historical_records: Historical daily consumption observations, or ``None``.
        z_score: Service factor ``z``.
        protection_horizon_days: Donor protection horizon ``H_prot`` in days.
        min_observations: Minimum valid historical observations required.
        override: Optional explicit safety-stock override.

    Returns:
        Immutable ``SafetyStockResult`` with status, integer units, and explanation.
    """
    if override is not None:
        return SafetyStockResult(
            facility_id=facility_id,
            medicine_id=medicine_id,
            status=SafetyStockStatus.OVERRIDE,
            safety_stock_units=override.safety_stock_units,
            daily_demand_std=None,
            observation_count=len(historical_records) if historical_records is not None else 0,
            protection_horizon_days=protection_horizon_days,
            z_score=z_score,
            explanation=(
                f"Explicit safety-stock override applied: {override.safety_stock_units} units."
            ),
        )

    if not historical_records:
        return SafetyStockResult(
            facility_id=facility_id,
            medicine_id=medicine_id,
            status=SafetyStockStatus.UNKNOWN,
            safety_stock_units=None,
            daily_demand_std=None,
            observation_count=0,
            protection_horizon_days=protection_horizon_days,
            z_score=z_score,
            explanation=(
                "Historical consumption series missing; cannot estimate daily demand standard "
                "deviation without silently treating missing observations as zero."
            ),
        )

    demand_window = extract_demand_window(historical_records, as_of_date)
    observed = demand_window.observed_records
    obs_count = len(observed)
    if obs_count < min_observations:
        return SafetyStockResult(
            facility_id=facility_id,
            medicine_id=medicine_id,
            status=SafetyStockStatus.UNKNOWN,
            safety_stock_units=None,
            daily_demand_std=None,
            observation_count=obs_count,
            protection_horizon_days=protection_horizon_days,
            z_score=z_score,
            explanation=(
                f"Insufficient historical observations ({obs_count} < {min_observations}) "
                "to estimate historical daily consumption standard deviation."
            ),
        )

    values = np.fromiter(
        (record.units_used for record in observed),
        dtype=np.float64,
        count=obs_count,
    )
    daily_std = float(np.std(values, ddof=1))
    raw_safety = z_score * daily_std * math.sqrt(protection_horizon_days)
    safety_units = int(math.ceil(raw_safety))

    return SafetyStockResult(
        facility_id=facility_id,
        medicine_id=medicine_id,
        status=SafetyStockStatus.CALCULATED,
        safety_stock_units=safety_units,
        daily_demand_std=daily_std,
        observation_count=obs_count,
        protection_horizon_days=protection_horizon_days,
        z_score=z_score,
        explanation=(
            f"ceil({z_score:.3f} * {daily_std:.4f} (sample ddof=1 across {obs_count} obs) "
            f"* sqrt({protection_horizon_days})) = {safety_units} units."
        ),
    )
