from typing import Final

# Historical consumption window configuration
HISTORY_WINDOW_DAYS: Final[int] = 90
MIN_OBSERVATIONS_FOR_BASELINE: Final[int] = 28

# Forecast horizon configuration
DEFAULT_FORECAST_HORIZON_DAYS: Final[int] = 30
MAX_FORECAST_HORIZON_DAYS: Final[int] = 365
DAYS_OF_COVER_HORIZON_DAYS: Final[int] = 7

# Simple Exponential Smoothing (SES) parameters
DEFAULT_SMOOTHING_ALPHA: Final[float] = 0.30
MIN_SMOOTHING_ALPHA: Final[float] = 0.0
MAX_SMOOTHING_ALPHA: Final[float] = 1.0

# Day-of-week seasonality parameters (Python date.weekday(): 0=Monday .. 6=Sunday)
DAYS_IN_WEEK: Final[int] = 7
MIN_WEEKDAY_OBSERVATIONS: Final[int] = 4
NEUTRAL_WEEKDAY_FACTOR: Final[float] = 1.0
WEEKDAY_SHRINKAGE_PRIOR_STRENGTH: Final[float] = 4.0
MIN_WEEKDAY_FACTOR: Final[float] = 0.25
MAX_WEEKDAY_FACTOR: Final[float] = 2.50
WEEKDAY_FACTOR_NORMALIZATION_ITERATIONS: Final[int] = 32
WEEKDAY_FACTOR_TOLERANCE: Final[float] = 1e-12

WEEKDAY_NAMES: Final[tuple[str, ...]] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)

# Uncertainty and prediction interval parameters
MIN_RESIDUAL_OBSERVATIONS: Final[int] = 2
PREDICTION_INTERVAL_Z_SCORE_95: Final[float] = 1.96
MIN_POSITIVE_DEMAND_THRESHOLD: Final[float] = 1e-9

# Risk classification thresholds (Days of Cover)
CRITICAL_DAYS_OF_COVER_MAX: Final[float] = 3.0
HIGH_DAYS_OF_COVER_MAX: Final[float] = 7.0
MEDIUM_DAYS_OF_COVER_MAX: Final[float] = 14.0

# Data quality and confidence assessment thresholds
HIGH_CONFIDENCE_MIN_COVERAGE: Final[float] = 0.85
MEDIUM_CONFIDENCE_MIN_COVERAGE: Final[float] = 0.50
HIGH_VOLATILITY_CV_THRESHOLD: Final[float] = 1.0
EXTREME_VOLATILITY_CV_THRESHOLD: Final[float] = 1.5
EXTREME_SPIKE_Z_THRESHOLD: Final[float] = 4.0
MIN_OBSERVATIONS_FOR_SPIKE_CHECK: Final[int] = 5
