from typing import Final

from app.engine.forecasting.constants import MIN_OBSERVATIONS_FOR_BASELINE
from app.engine.forecasting.domain import ConfidenceStatus

# Default planning and service-level configuration
DEFAULT_TARGET_COVER_DAYS: Final[int] = 14
DEFAULT_SAFETY_STOCK_Z_SCORE: Final[float] = 1.645
DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS: Final[int] = MIN_OBSERVATIONS_FOR_BASELINE
DEFAULT_MINIMUM_FORECAST_CONFIDENCE: Final[ConfidenceStatus] = ConfidenceStatus.LOW
MAX_PROCUREMENT_HORIZON_DAYS: Final[int] = 365

# Numerical tolerances
ORDER_ROUNDING_EPSILON: Final[float] = 1e-9
CONSERVATION_TOLERANCE: Final[float] = 1e-6
MIN_POSITIVE_NEED: Final[float] = 1e-9
