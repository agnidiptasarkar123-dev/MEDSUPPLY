from collections.abc import Sequence
from typing import Final

from app.engine.expiry.constants import (
    DEFAULT_CRITICAL_EXPIRY_DAYS,
    DEFAULT_HIGH_EXPIRY_DAYS,
    DEFAULT_MEDIUM_EXPIRY_DAYS,
    MIN_POSITIVE_WASTAGE_THRESHOLD,
)
from app.engine.expiry.domain import ExpiryConfig, ExpiryRiskTier

# Deterministic severity ordering (lower rank = higher urgency/severity)
EXPIRY_RISK_SEVERITY_RANK: Final[dict[ExpiryRiskTier, int]] = {
    ExpiryRiskTier.EXPIRED: 0,
    ExpiryRiskTier.CRITICAL: 1,
    ExpiryRiskTier.HIGH: 2,
    ExpiryRiskTier.MEDIUM: 3,
    ExpiryRiskTier.UNKNOWN: 4,
    ExpiryRiskTier.LOW: 5,
}


def classify_expiry_risk(
    *,
    days_until_expiry: int,
    projected_wastage: float | None,
    config: ExpiryConfig | None = None,
) -> ExpiryRiskTier:
    """Classify expiry wastage risk deterministically from remaining shelf life and wastage.

    Rules:
    - ``EXPIRED``: ``days_until_expiry < 0`` (precedes all other tiers).
    - ``UNKNOWN``: ``projected_wastage is None`` (insufficient forecast data).
    - ``CRITICAL``: ``days_until_expiry <= critical_days`` (default 7) and wastage > 0.
    - ``HIGH``: ``days_until_expiry <= high_days`` (default 14) and wastage > 0.
    - ``MEDIUM``: ``days_until_expiry <= medium_days`` (default 30) and wastage > 0.
    - ``LOW``: zero projected wastage or beyond the medium expiry window.

    Args:
        days_until_expiry: Calendar days from ``as_of_date`` to ``expiry_date``.
        projected_wastage: Simulated remaining units at expiry, or ``None`` if unknown.
        config: Optional ``ExpiryConfig`` supplying thresholds.

    Returns:
        Deterministic ``ExpiryRiskTier``.
    """
    if days_until_expiry < 0:
        return ExpiryRiskTier.EXPIRED
    if projected_wastage is None:
        return ExpiryRiskTier.UNKNOWN
    if projected_wastage <= MIN_POSITIVE_WASTAGE_THRESHOLD:
        return ExpiryRiskTier.LOW

    critical_days = (
        config.critical_days_threshold if config is not None else DEFAULT_CRITICAL_EXPIRY_DAYS
    )
    high_days = config.high_days_threshold if config is not None else DEFAULT_HIGH_EXPIRY_DAYS
    medium_days = config.medium_days_threshold if config is not None else DEFAULT_MEDIUM_EXPIRY_DAYS

    if days_until_expiry <= critical_days:
        return ExpiryRiskTier.CRITICAL
    if days_until_expiry <= high_days:
        return ExpiryRiskTier.HIGH
    if days_until_expiry <= medium_days:
        return ExpiryRiskTier.MEDIUM
    return ExpiryRiskTier.LOW


def aggregate_overall_expiry_risk(
    batch_risks: Sequence[ExpiryRiskTier],
    *,
    forecast_ready: bool,
) -> ExpiryRiskTier:
    """Derive facility-medicine expiry status from batch-level risk classifications.

    Args:
        batch_risks: Expiry risk tiers for all batches in the snapshot.
        forecast_ready: Whether the underlying forecast supported FEFO projection.

    Returns:
        Highest-severity ``ExpiryRiskTier`` present, or ``LOW``/``UNKNOWN`` if empty.
    """
    if not forecast_ready:
        if ExpiryRiskTier.EXPIRED in batch_risks:
            return ExpiryRiskTier.EXPIRED
        return ExpiryRiskTier.UNKNOWN
    if not batch_risks:
        return ExpiryRiskTier.LOW
    return min(batch_risks, key=lambda tier: EXPIRY_RISK_SEVERITY_RANK[tier])
