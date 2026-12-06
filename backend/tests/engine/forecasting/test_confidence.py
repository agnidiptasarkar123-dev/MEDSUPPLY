import datetime

import pytest
from app.engine.forecasting.confidence import (
    assess_confidence_and_quality,
    estimate_residual_std,
)
from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.forecasting.validation import ForecastValidationError


def test_estimate_residual_std_sufficient_and_insufficient():
    assert estimate_residual_std([]) is None
    assert estimate_residual_std([1.5]) is None
    assert estimate_residual_std([1.0, 2.0, 3.0], min_residuals=4) is None
    assert estimate_residual_std([1.0, 3.0]) == pytest.approx(1.4142135623730951)
    with pytest.raises(ForecastValidationError):
        estimate_residual_std([1.0, 2.0], min_residuals=1)


def test_assess_confidence_all_tiers_and_warnings():
    as_of = datetime.date(2026, 4, 1)

    # 1. Invalid expected_window_days
    with pytest.raises(ForecastValidationError):
        assess_confidence_and_quality(
            as_of_date=as_of,
            observation_count=10,
            missing_days_count=0,
            expected_window_days=0,
            residual_count=9,
            residual_std=1.0,
            forecast_daily_demand=5.0,
            fallback_weekdays=(),
            expired_stock=0,
            expired_batch_count=0,
        )

    # 2. Insufficient observations (<28) with expired stock & missing days
    low_obs = assess_confidence_and_quality(
        as_of_date=as_of,
        observation_count=20,
        missing_days_count=70,
        residual_count=19,
        residual_std=1.0,
        forecast_daily_demand=None,
        fallback_weekdays=(0, 1),
        expired_stock=12,
        expired_batch_count=2,
    )
    assert low_obs.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
    assert any("Expired" in w or "Excluded 12 expired" in w for w in low_obs.degradation_reasons)
    assert any("Missing 70" in w for w in low_obs.degradation_reasons)

    # 3. Residual std None
    no_resid = assess_confidence_and_quality(
        as_of_date=as_of,
        observation_count=30,
        missing_days_count=60,
        residual_count=1,
        residual_std=None,
        forecast_daily_demand=5.0,
        fallback_weekdays=(),
        expired_stock=0,
        expired_batch_count=0,
    )
    assert no_resid.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
    assert any("Insufficient residual observations" in w for w in no_resid.degradation_reasons)

    # 4. Zero demand -> INSUFFICIENT_DATA
    zero_dem = assess_confidence_and_quality(
        as_of_date=as_of,
        observation_count=90,
        missing_days_count=0,
        residual_count=89,
        residual_std=0.0,
        forecast_daily_demand=0.0,
        fallback_weekdays=(),
        expired_stock=0,
        expired_batch_count=0,
    )
    assert zero_dem.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA

    # 5. Low confidence due to extreme CV (>1.5) and low coverage (<50%)
    low_conf = assess_confidence_and_quality(
        as_of_date=as_of,
        observation_count=35,
        missing_days_count=55,
        residual_count=34,
        residual_std=18.0,
        forecast_daily_demand=10.0,
        fallback_weekdays=(6,),
        expired_stock=0,
        expired_batch_count=0,
        spike_warning="Extreme spike",
    )
    assert low_conf.confidence_status == ConfidenceStatus.LOW
    assert any("Neutral weekday factor" in w for w in low_conf.degradation_reasons)
    assert any("High demand residual variability" in w for w in low_conf.degradation_reasons)

    # 6. Medium confidence due to fallback weekday even with good coverage
    med_conf = assess_confidence_and_quality(
        as_of_date=as_of,
        observation_count=80,
        missing_days_count=10,
        residual_count=79,
        residual_std=2.0,
        forecast_daily_demand=10.0,
        fallback_weekdays=(6,),
        expired_stock=0,
        expired_batch_count=0,
    )
    assert med_conf.confidence_status == ConfidenceStatus.MEDIUM

    # 7. High confidence when all quality criteria pass
    high_conf = assess_confidence_and_quality(
        as_of_date=as_of,
        observation_count=90,
        missing_days_count=0,
        residual_count=89,
        residual_std=2.0,
        forecast_daily_demand=10.0,
        fallback_weekdays=(),
        expired_stock=0,
        expired_batch_count=0,
    )
    assert high_conf.confidence_status == ConfidenceStatus.HIGH
    assert high_conf.degradation_reasons == ()
