from typing import Final

from app.engine.forecasting.constants import MIN_OBSERVATIONS_FOR_BASELINE
from app.engine.forecasting.domain import ConfidenceStatus, RiskTier

# Default planning horizons
DEFAULT_TARGET_COVER_DAYS: Final[int] = 14
DEFAULT_DONOR_PROTECTION_HORIZON_DAYS: Final[int] = 14
MAX_PLANNING_HORIZON_DAYS: Final[int] = 365

# Safety stock configuration (one-sided ~95% normal service factor z = 1.645)
DEFAULT_SAFETY_STOCK_Z_SCORE: Final[float] = 1.645
DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS: Final[int] = MIN_OBSERVATIONS_FOR_BASELINE

# Eligibility policies
DEFAULT_ELIGIBLE_RECEIVER_RISK_TIERS: Final[tuple[RiskTier, ...]] = (
    RiskTier.CRITICAL,
    RiskTier.HIGH,
)
DEFAULT_MINIMUM_FORECAST_CONFIDENCE: Final[ConfidenceStatus] = ConfidenceStatus.LOW

# Confidence ordering (higher rank = higher confidence)
CONFIDENCE_RANK: Final[dict[ConfidenceStatus, int]] = {
    ConfidenceStatus.INSUFFICIENT_DATA: 0,
    ConfidenceStatus.LOW: 1,
    ConfidenceStatus.MEDIUM: 2,
    ConfidenceStatus.HIGH: 3,
}

# Receiver urgency ordering (lower rank = higher urgency)
RECEIVER_RISK_RANK: Final[dict[RiskTier, int]] = {
    RiskTier.CRITICAL: 0,
    RiskTier.HIGH: 1,
    RiskTier.MEDIUM: 2,
    RiskTier.LOW: 3,
    RiskTier.UNKNOWN: 4,
}

# Numerical tolerances and allocation limits
DEFAULT_MAX_PROPOSALS: Final[int] = 10_000
CONSERVATION_TOLERANCE: Final[float] = 1e-6
MIN_POSITIVE_VALUE: Final[float] = 1e-9
