import pytest
from app.engine.expiry import (
    ExpiryConfig,
    ExpiryRiskTier,
    aggregate_overall_expiry_risk,
    classify_expiry_risk,
)


@pytest.mark.parametrize(
    ("days_until_expiry", "projected_wastage", "expected"),
    [
        (-1, 50.0, ExpiryRiskTier.EXPIRED),
        (-10, None, ExpiryRiskTier.EXPIRED),
        (5, None, ExpiryRiskTier.UNKNOWN),
        (0, 0.0, ExpiryRiskTier.LOW),
        (3, 0.0, ExpiryRiskTier.LOW),
        (0, 1.0, ExpiryRiskTier.CRITICAL),
        (7, 1.0, ExpiryRiskTier.CRITICAL),
        (8, 1.0, ExpiryRiskTier.HIGH),
        (14, 1.0, ExpiryRiskTier.HIGH),
        (15, 1.0, ExpiryRiskTier.MEDIUM),
        (30, 1.0, ExpiryRiskTier.MEDIUM),
        (31, 1.0, ExpiryRiskTier.LOW),
    ],
)
def test_classify_expiry_risk_rules(days_until_expiry, projected_wastage, expected):
    assert (
        classify_expiry_risk(
            days_until_expiry=days_until_expiry,
            projected_wastage=projected_wastage,
            config=ExpiryConfig(),
        )
        == expected
    )


def test_aggregate_overall_expiry_risk():
    assert aggregate_overall_expiry_risk([], forecast_ready=False) == ExpiryRiskTier.UNKNOWN
    assert (
        aggregate_overall_expiry_risk(
            [ExpiryRiskTier.UNKNOWN, ExpiryRiskTier.EXPIRED],
            forecast_ready=False,
        )
        == ExpiryRiskTier.EXPIRED
    )
    assert aggregate_overall_expiry_risk([], forecast_ready=True) == ExpiryRiskTier.LOW
    assert (
        aggregate_overall_expiry_risk(
            [ExpiryRiskTier.LOW, ExpiryRiskTier.MEDIUM, ExpiryRiskTier.CRITICAL],
            forecast_ready=True,
        )
        == ExpiryRiskTier.CRITICAL
    )
