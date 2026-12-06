from collections.abc import Sequence

from app.engine.forecasting.confidence import (
    assess_confidence_and_quality,
    estimate_residual_std,
)
from app.engine.forecasting.constants import (
    CRITICAL_DAYS_OF_COVER_MAX,
    DAYS_OF_COVER_HORIZON_DAYS,
    HIGH_DAYS_OF_COVER_MAX,
    HISTORY_WINDOW_DAYS,
    MEDIUM_DAYS_OF_COVER_MAX,
    MIN_OBSERVATIONS_FOR_BASELINE,
    MIN_WEEKDAY_OBSERVATIONS,
    PREDICTION_INTERVAL_Z_SCORE_95,
    WEEKDAY_NAMES,
    WEEKDAY_SHRINKAGE_PRIOR_STRENGTH,
)
from app.engine.forecasting.demand import detect_irregular_consumption, extract_demand_window
from app.engine.forecasting.domain import (
    DailyForecastPoint,
    DemandWindowSummary,
    ForecastInput,
    ForecastResponse,
    InventorySummary,
    ReasoningTrace,
    RiskTier,
    SeasonalityResult,
    UncertaintyAssessment,
)
from app.engine.forecasting.exponential_smoothing import (
    generate_daily_forecasts,
    run_simple_exponential_smoothing,
)
from app.engine.forecasting.inventory import summarize_inventory
from app.engine.forecasting.risk import (
    calculate_average_daily_demand,
    calculate_days_of_cover,
    calculate_stockout_date,
    classify_risk,
)
from app.engine.forecasting.seasonality import (
    deseasonalise_observations,
    estimate_weekday_factors,
)


def _format_weekday_factors(seasonality: SeasonalityResult | None) -> str:
    if seasonality is None:
        return (
            "Not applied: insufficient historical observations "
            f"(< {MIN_OBSERVATIONS_FOR_BASELINE})."
        )
    factor_summary = ", ".join(
        f"{WEEKDAY_NAMES[idx][:3]}={seasonality.weekday_factors[idx]:.3f}"
        f"(n={seasonality.weekday_counts[idx]})"
        for idx in range(7)
    )
    if not seasonality.applied:
        return (
            "Neutral factor 1.000 applied across all weekdays "
            f"(insufficient weekday evidence or non-positive mean): {factor_summary}."
        )
    return (
        f"Empirical Bayes shrinkage towards global mean (k={WEEKDAY_SHRINKAGE_PRIOR_STRENGTH:.1f}, "
        f"min_weekday_obs={MIN_WEEKDAY_OBSERVATIONS}), bounded and normalized to mean 1.0: "
        f"{factor_summary}."
    )


def _build_reasoning_trace(
    *,
    request: ForecastInput,
    inventory: InventorySummary,
    demand_window: DemandWindowSummary,
    seasonality: SeasonalityResult | None,
    forecast_daily_demand: float | None,
    uncertainty: UncertaintyAssessment,
    days_of_cover: float | None,
    predicted_stockout_date_str: str,
    risk_tier: RiskTier,
) -> ReasoningTrace:
    observed_count = len(demand_window.observed_records)
    missing_count = len(demand_window.missing_dates)
    active_batches = sum(1 for b in request.inventory_batches if b.quantity > 0)
    inputs_used = (
        f"Facility={request.facility.facility_id} ({request.facility.facility_name}), "
        f"Medicine={request.medicine.medicine_id} ({request.medicine.medicine_name}, "
        f"unit={request.medicine.unit}, criticality={request.medicine.criticality.value}), "
        f"as_of_date={request.as_of_date.isoformat()}, "
        f"observed_records={observed_count}, non_zero_batches={active_batches}, "
        f"horizon_days={request.forecast_horizon_days}."
    )
    historical_period = (
        f"{demand_window.window_start.isoformat()} through "
        f"{demand_window.window_end.isoformat()} inclusive "
        f"({demand_window.expected_days} calendar days): "
        f"{observed_count} valid observation(s) "
        f"({demand_window.zero_consumption_count} genuine zero), "
        f"{missing_count} missing day(s), "
        f"{demand_window.out_of_window_count} older out-of-window record(s) excluded."
    )
    usable_inventory_calculation = (
        f"USABLE_STOCK = {inventory.usable_stock} {request.medicine.unit} "
        f"(batches with expiry_date >= {request.as_of_date.isoformat()}); "
        f"EXPIRED_STOCK = {inventory.expired_stock} {request.medicine.unit} excluded."
    )
    smoothing_alpha = (
        f"Simple Exponential Smoothing alpha = {request.alpha:.2f} "
        f"with L(t) = {request.alpha:.2f}*X(t) + {1.0 - request.alpha:.2f}*L(t-1)."
    )
    weekday_adjustment_method = _format_weekday_factors(seasonality)

    if forecast_daily_demand is None:
        forecast_daily_demand_text = (
            "Unavailable: fewer than "
            f"{MIN_OBSERVATIONS_FOR_BASELINE} valid historical observations."
        )
        confidence_text = (
            "Prediction intervals omitted because baseline forecasting requires at least "
            f"{MIN_OBSERVATIONS_FOR_BASELINE} valid observations."
        )
    else:
        forecast_daily_demand_text = (
            f"7-day average predicted demand = {forecast_daily_demand:.4f} "
            f"{request.medicine.unit}/day (mean over {DAYS_OF_COVER_HORIZON_DAYS} days "
            f"starting {request.as_of_date.isoformat()})."
        )
        confidence_text = (
            f"Approximate 95% horizon-scaled normal band: "
            f"mean +/- {PREDICTION_INTERVAL_Z_SCORE_95:.2f} * residual_std * sqrt(step), "
            f"clamped >= 0.0; residual_std={uncertainty.residual_std:.4f} "
            f"from {uncertainty.residual_count} one-step-ahead residual(s) (ddof=1); "
            f"confidence={uncertainty.confidence_status.value}."
        )

    if days_of_cover is None:
        days_of_cover_text = "DAYS_OF_COVER = UNKNOWN (no reliable positive forecast daily demand)."
    else:
        days_of_cover_text = (
            f"DAYS_OF_COVER = {inventory.usable_stock} / {forecast_daily_demand:.4f} = "
            f"{days_of_cover:.4f} days."
        )

    risk_threshold_applied = (
        f"Risk tier {risk_tier.value} under thresholds: "
        f"CRITICAL <= {CRITICAL_DAYS_OF_COVER_MAX:.0f}, "
        f"HIGH <= {HIGH_DAYS_OF_COVER_MAX:.0f}, "
        f"MEDIUM <= {MEDIUM_DAYS_OF_COVER_MAX:.0f}, "
        f"LOW > {MEDIUM_DAYS_OF_COVER_MAX:.0f}, UNKNOWN when demand unavailable."
    )

    return ReasoningTrace(
        inputs_used=inputs_used,
        historical_period=historical_period,
        usable_inventory_calculation=usable_inventory_calculation,
        smoothing_alpha=smoothing_alpha,
        weekday_adjustment_method=weekday_adjustment_method,
        forecast_daily_demand=forecast_daily_demand_text,
        confidence_interval_methodology=confidence_text,
        days_of_cover_formula=days_of_cover_text,
        risk_threshold_applied=risk_threshold_applied,
        predicted_stockout_date=predicted_stockout_date_str,
        data_quality_warnings=uncertainty.degradation_reasons,
    )


def forecast_facility_medicine(request: ForecastInput) -> ForecastResponse:
    """Execute deterministic stockout forecasting for one facility-medicine pair.

    Args:
        request: Validated, immutable ``ForecastInput`` contract.

    Returns:
        Strongly typed ``ForecastResponse`` with daily forecasts, risk tier,
        uncertainty metrics, and an exact calculation-backed reasoning trace.
    """
    inventory = summarize_inventory(
        batches=request.inventory_batches,
        as_of_date=request.as_of_date,
    )
    demand_window = extract_demand_window(
        records=request.consumption_history,
        as_of_date=request.as_of_date,
        window_days=HISTORY_WINDOW_DAYS,
    )
    observed = demand_window.observed_records
    observation_count = len(observed)
    missing_count = len(demand_window.missing_dates)

    if observation_count < MIN_OBSERVATIONS_FOR_BASELINE:
        uncertainty = assess_confidence_and_quality(
            as_of_date=request.as_of_date,
            observation_count=observation_count,
            missing_days_count=missing_count,
            expected_window_days=HISTORY_WINDOW_DAYS,
            residual_count=max(0, observation_count - 1),
            residual_std=None,
            forecast_daily_demand=None,
            fallback_weekdays=tuple(range(7)),
            expired_stock=inventory.expired_stock,
            expired_batch_count=inventory.expired_batch_count,
        )
        trace = _build_reasoning_trace(
            request=request,
            inventory=inventory,
            demand_window=demand_window,
            seasonality=None,
            forecast_daily_demand=None,
            uncertainty=uncertainty,
            days_of_cover=None,
            predicted_stockout_date_str=(
                "UNKNOWN: insufficient historical observations to forecast stockout date."
            ),
            risk_tier=RiskTier.UNKNOWN,
        )
        return ForecastResponse(
            facility_id=request.facility.facility_id,
            facility_name=request.facility.facility_name,
            medicine_id=request.medicine.medicine_id,
            medicine_name=request.medicine.medicine_name,
            unit=request.medicine.unit,
            criticality=request.medicine.criticality,
            as_of_date=request.as_of_date,
            usable_stock=inventory.usable_stock,
            expired_stock=inventory.expired_stock,
            forecast_daily_demand=None,
            demand_std=None,
            demand_lower_bound=None,
            demand_upper_bound=None,
            days_of_cover=None,
            predicted_stockout_date=None,
            risk_tier=RiskTier.UNKNOWN,
            observation_count=observation_count,
            observation_coverage=uncertainty.observation_coverage,
            confidence_status=uncertainty.confidence_status,
            data_quality_warnings=uncertainty.degradation_reasons,
            forecast_horizon_days=request.forecast_horizon_days,
            daily_forecasts=(),
            reasoning_trace=trace,
        )

    seasonality = estimate_weekday_factors(observed)
    deseasonalised = deseasonalise_observations(observed, seasonality.weekday_factors)
    actual_values = tuple(record.units_used for record in observed)
    observation_dates = tuple(record.date for record in observed)

    smoothing = run_simple_exponential_smoothing(
        deseasonalised_values=deseasonalised,
        actual_values=actual_values,
        observation_dates=observation_dates,
        weekday_factors=seasonality.weekday_factors,
        alpha=request.alpha,
    )
    residual_std = estimate_residual_std(smoothing.residuals)
    assert residual_std is not None

    internal_horizon = max(request.forecast_horizon_days, DAYS_OF_COVER_HORIZON_DAYS)
    all_forecasts: tuple[DailyForecastPoint, ...] = generate_daily_forecasts(
        smoothed_level=smoothing.final_level,
        weekday_factors=seasonality.weekday_factors,
        residual_std=residual_std,
        as_of_date=request.as_of_date,
        horizon_days=internal_horizon,
    )
    output_forecasts = all_forecasts[: request.forecast_horizon_days]
    seven_day_forecasts = all_forecasts[:DAYS_OF_COVER_HORIZON_DAYS]

    forecast_daily_demand = calculate_average_daily_demand(
        seven_day_forecasts,
        window_days=DAYS_OF_COVER_HORIZON_DAYS,
    )
    demand_lower_bound = (
        sum(point.lower_prediction_bound for point in seven_day_forecasts)
        / DAYS_OF_COVER_HORIZON_DAYS
    )
    demand_upper_bound = (
        sum(point.upper_prediction_bound for point in seven_day_forecasts)
        / DAYS_OF_COVER_HORIZON_DAYS
    )

    days_of_cover = calculate_days_of_cover(
        usable_stock=inventory.usable_stock,
        forecast_daily_demand=forecast_daily_demand,
    )
    predicted_stockout_date, overflow_warning = calculate_stockout_date(
        as_of_date=request.as_of_date,
        usable_stock=inventory.usable_stock,
        days_of_cover=days_of_cover,
    )
    risk_tier = classify_risk(days_of_cover)
    spike_warning = detect_irregular_consumption(actual_values)
    extra_warnings = (overflow_warning,) if overflow_warning is not None else ()

    uncertainty = assess_confidence_and_quality(
        as_of_date=request.as_of_date,
        observation_count=observation_count,
        missing_days_count=missing_count,
        expected_window_days=HISTORY_WINDOW_DAYS,
        residual_count=len(smoothing.residuals),
        residual_std=residual_std,
        forecast_daily_demand=forecast_daily_demand,
        fallback_weekdays=seasonality.fallback_weekdays,
        expired_stock=inventory.expired_stock,
        expired_batch_count=inventory.expired_batch_count,
        spike_warning=spike_warning,
        additional_warnings=extra_warnings,
    )

    if predicted_stockout_date is None:
        stockout_str = (
            "UNKNOWN: cannot estimate stockout date without positive demand or representable date."
        )
    elif inventory.usable_stock == 0:
        stockout_str = (
            f"{predicted_stockout_date.isoformat()} "
            f"(immediate stockout: USABLE_STOCK = 0 as of {request.as_of_date.isoformat()})."
        )
    else:
        stockout_str = (
            f"{predicted_stockout_date.isoformat()} "
            f"(as_of_date {request.as_of_date.isoformat()} + ceil({days_of_cover:.4f}) days)."
        )

    trace = _build_reasoning_trace(
        request=request,
        inventory=inventory,
        demand_window=demand_window,
        seasonality=seasonality,
        forecast_daily_demand=forecast_daily_demand,
        uncertainty=uncertainty,
        days_of_cover=days_of_cover,
        predicted_stockout_date_str=stockout_str,
        risk_tier=risk_tier,
    )

    return ForecastResponse(
        facility_id=request.facility.facility_id,
        facility_name=request.facility.facility_name,
        medicine_id=request.medicine.medicine_id,
        medicine_name=request.medicine.medicine_name,
        unit=request.medicine.unit,
        criticality=request.medicine.criticality,
        as_of_date=request.as_of_date,
        usable_stock=inventory.usable_stock,
        expired_stock=inventory.expired_stock,
        forecast_daily_demand=forecast_daily_demand,
        demand_std=residual_std,
        demand_lower_bound=demand_lower_bound,
        demand_upper_bound=demand_upper_bound,
        days_of_cover=days_of_cover,
        predicted_stockout_date=predicted_stockout_date,
        risk_tier=risk_tier,
        observation_count=observation_count,
        observation_coverage=uncertainty.observation_coverage,
        confidence_status=uncertainty.confidence_status,
        data_quality_warnings=uncertainty.degradation_reasons,
        forecast_horizon_days=request.forecast_horizon_days,
        daily_forecasts=output_forecasts,
        reasoning_trace=trace,
    )


def forecast_batch(requests: Sequence[ForecastInput]) -> tuple[ForecastResponse, ...]:
    """Run stockout forecasting deterministically across a batch of facility-medicine inputs.

    Args:
        requests: Sequence of validated ``ForecastInput`` requests.

    Returns:
        Tuple of ``ForecastResponse`` objects preserving input ordering.
    """
    return tuple(forecast_facility_medicine(request) for request in requests)
