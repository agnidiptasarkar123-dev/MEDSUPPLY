import datetime
from collections.abc import Sequence

import numpy as np

from app.engine.forecasting.constants import (
    EXTREME_SPIKE_Z_THRESHOLD,
    HISTORY_WINDOW_DAYS,
    MIN_OBSERVATIONS_FOR_SPIKE_CHECK,
)
from app.engine.forecasting.domain import DailyConsumptionRecord, DemandWindowSummary
from app.engine.forecasting.validation import (
    ForecastValidationError,
    validate_consumption_history,
    validate_date_value,
    validate_non_negative_int,
)


def get_history_window_bounds(
    as_of_date: datetime.date,
    window_days: int = HISTORY_WINDOW_DAYS,
) -> tuple[datetime.date, datetime.date]:
    """Compute the inclusive historical lookback window ``[D - window_days, D - 1]``.

    Args:
        as_of_date: Reference date ``D``.
        window_days: Number of completed calendar days preceding ``D``.

    Returns:
        Tuple ``(window_start, window_end)`` inclusive.

    Raises:
        ForecastValidationError: If ``as_of_date`` is invalid or ``window_days < 1``.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    validated_days = validate_non_negative_int(window_days, "window_days")
    if validated_days < 1:
        raise ForecastValidationError("window_days must be at least 1.")
    window_start = ref_date - datetime.timedelta(days=validated_days)
    window_end = ref_date - datetime.timedelta(days=1)
    return (window_start, window_end)


def extract_demand_window(
    records: Sequence[DailyConsumptionRecord],
    as_of_date: datetime.date,
    window_days: int = HISTORY_WINDOW_DAYS,
) -> DemandWindowSummary:
    """Extract and summarize valid observations inside the 90-day completed window.

    Missing calendar dates within the window are tracked explicitly and are never
    converted into zero consumption. Genuine zero-consumption records are preserved
    and counted separately. Input records are never mutated.

    Args:
        records: Historical consumption records.
        as_of_date: Reference date ``D``.
        window_days: Length of completed lookback window (default 90 days).

    Returns:
        Immutable ``DemandWindowSummary`` with sorted in-window observations and
        explicit missing dates.

    Raises:
        ForecastValidationError: If validation fails on any input record or parameter.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    window_start, window_end = get_history_window_bounds(ref_date, window_days=window_days)
    sorted_records = validate_consumption_history(records, ref_date)

    observed = tuple(
        record for record in sorted_records if window_start <= record.date <= window_end
    )
    out_of_window_count = len(sorted_records) - len(observed)

    observed_dates = {record.date for record in observed}
    missing_dates = tuple(
        day
        for offset in range(window_days)
        if (day := window_start + datetime.timedelta(days=offset)) not in observed_dates
    )

    zero_consumption_count = sum(1 for record in observed if record.units_used == 0.0)
    if observed:
        values = np.fromiter(
            (record.units_used for record in observed),
            dtype=np.float64,
            count=len(observed),
        )
        global_mean: float | None = float(np.mean(values))
    else:
        global_mean = None

    return DemandWindowSummary(
        window_start=window_start,
        window_end=window_end,
        expected_days=window_days,
        observed_records=observed,
        missing_dates=missing_dates,
        zero_consumption_count=zero_consumption_count,
        out_of_window_count=out_of_window_count,
        global_mean=global_mean,
    )


def detect_irregular_consumption(values: Sequence[float]) -> str | None:
    """Detect extreme consumption spikes using sample z-score analysis.

    Args:
        values: Observed daily consumption quantities in chronological order.

    Returns:
        Diagnostic warning string if an extreme spike is detected, otherwise ``None``.
    """
    if len(values) < MIN_OBSERVATIONS_FOR_SPIKE_CHECK:
        return None
    arr = np.asarray(values, dtype=np.float64)
    mean_val = float(np.mean(arr))
    std_val = float(np.std(arr, ddof=1))
    if std_val <= 0.0:
        return None
    max_val = float(np.max(arr))
    z_score = (max_val - mean_val) / std_val
    if z_score > EXTREME_SPIKE_Z_THRESHOLD:
        return (
            f"Extreme consumption spike detected (max={max_val:.2f}, "
            f"mean={mean_val:.2f}, z={z_score:.2f} > {EXTREME_SPIKE_Z_THRESHOLD:.1f})."
        )
    return None
