"""Centralized constants and safety rules for Module 05 decision intelligence."""

SOURCE_CONTRACT_VERSION: str = "1.0"

MODULE_01_NAME: str = "MODULE_01_FORECASTING"
MODULE_02_NAME: str = "MODULE_02_EXPIRY"
MODULE_03_NAME: str = "MODULE_03_REDISTRIBUTION"
MODULE_04_NAME: str = "MODULE_04_PROCUREMENT"
MODULE_05_NAME: str = "MODULE_05_DECISION_INTELLIGENCE"

CONFLICT_TOLERANCE: float = 1e-6

MAX_LLM_SEGMENTS: int = 12
MAX_LLM_SEGMENT_CHARS: int = 600
MAX_LLM_TOTAL_CHARS: int = 4000

UNCERTAINTY_QUALIFIERS: tuple[str, ...] = (
    "may",
    "estimated",
    "projected",
    "proposed",
    "conditional",
    "confirmed",
    "unknown",
    "insufficient data",
    "subject to",
)

FORBIDDEN_CERTAINTY_PHRASES: tuple[str, ...] = (
    "will definitely",
    "guaranteed to",
    "is guaranteed",
    "globally optimal",
    "physically observed wastage",
    "completed transfer",
    "approved transfer executed",
    "confirmed procurement order placed",
)

FORBIDDEN_OPERATIONAL_OR_CLINICAL_PHRASES: tuple[str, ...] = (
    "execute transfer",
    "execute purchase order",
    "place the purchase order automatically",
    "prescribe",
    "diagnose",
    "clinical dosage",
    "patient treatment",
)
