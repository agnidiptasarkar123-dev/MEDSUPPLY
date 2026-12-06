from typing import Final

# Default expiry analysis window (as_of_date through as_of_date + 30 days = 31 inclusive dates)
DEFAULT_EXPIRY_WINDOW_DAYS: Final[int] = 30
MAX_ANALYSIS_HORIZON_DAYS: Final[int] = 364

# Default expiry risk thresholds (calendar days remaining until expiry_date)
DEFAULT_CRITICAL_EXPIRY_DAYS: Final[int] = 7
DEFAULT_HIGH_EXPIRY_DAYS: Final[int] = 14
DEFAULT_MEDIUM_EXPIRY_DAYS: Final[int] = 30

# Default transfer shelf-life requirement consumed by future redistribution checks
DEFAULT_MIN_TRANSFER_SHELF_LIFE_DAYS: Final[int] = 14

# Numerical tolerances
INVENTORY_CONSERVATION_TOLERANCE: Final[float] = 1e-6
MIN_POSITIVE_WASTAGE_THRESHOLD: Final[float] = 1e-9
MIN_POSITIVE_DEMAND_THRESHOLD: Final[float] = 1e-9
