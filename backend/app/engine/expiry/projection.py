import datetime
from dataclasses import dataclass

from app.engine.expiry.domain import ExpiryInput, FEFOProjection, ScenarioWastageRange
from app.engine.expiry.fefo import DemandScenario, simulate_fefo
from app.engine.expiry.validation import has_complete_forecast_coverage
from app.engine.forecasting.domain import ConfidenceStatus


@dataclass(frozen=True, slots=True)
class ForecastReadiness:
    """Result of checking whether Module 01 forecast output supports FEFO projection."""

    is_ready: bool
    simulation_end_date: datetime.date
    warnings: tuple[str, ...]


def evaluate_forecast_readiness(request: ExpiryInput) -> ForecastReadiness:
    """Assess whether Module 01 forecast data supports reliable FEFO expiry projection.

    Never extrapolates missing forecast dates or fabricates demand when confidence is
    ``INSUFFICIENT_DATA``.

    Args:
        request: Validated ``ExpiryInput`` snapshot.

    Returns:
        Immutable ``ForecastReadiness`` containing readiness flag and diagnostic warnings.
    """
    as_of = request.forecast.as_of_date
    horizon_days = request.config.effective_horizon_days
    simulation_end_date = as_of + datetime.timedelta(days=horizon_days)
    warnings: list[str] = list(request.forecast.data_quality_warnings)

    if (
        request.forecast.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
        or request.forecast.forecast_daily_demand is None
    ):
        warnings.append(
            "Module 01 forecast confidence is insufficient; projected expiry wastage "
            "cannot be reliably estimated without fabricating demand."
        )
        return ForecastReadiness(
            is_ready=False,
            simulation_end_date=simulation_end_date,
            warnings=tuple(warnings),
        )

    is_complete, missing_dates = has_complete_forecast_coverage(
        request.forecast.daily_forecasts,
        as_of_date=as_of,
        simulation_end_date=simulation_end_date,
    )
    if not is_complete:
        warnings.append(
            f"Incomplete Module 01 forecast coverage through {simulation_end_date.isoformat()}: "
            f"missing {len(missing_dates)} simulation date(s) "
            f"(first missing: {missing_dates[0].isoformat()}). "
            "Request a 31-day forecast horizon from Module 01."
        )
        return ForecastReadiness(
            is_ready=False,
            simulation_end_date=simulation_end_date,
            warnings=tuple(warnings),
        )

    return ForecastReadiness(
        is_ready=True,
        simulation_end_date=simulation_end_date,
        warnings=tuple(warnings),
    )


def run_wastage_sensitivity_scenarios(
    request: ExpiryInput,
    simulation_end_date: datetime.date,
    expected_projection: FEFOProjection | None,
) -> ScenarioWastageRange:
    """Compute Low/Expected/High demand sensitivity wastage using Module 01 bounds.

    Sensitivity bounds are not available when expected projection is unavailable,
    sensitivity scenarios are disabled in config, or ``demand_std`` is ``None``.

    Args:
        request: Validated ``ExpiryInput`` snapshot.
        simulation_end_date: Inclusive simulation end date.
        expected_projection: Primary expected-demand FEFO projection, if available.

    Returns:
        Immutable ``ScenarioWastageRange`` preserving directionality and caveats.
    """
    if expected_projection is None:
        return ScenarioWastageRange(
            available=False,
            low_demand_wastage=None,
            expected_demand_wastage=None,
            high_demand_wastage=None,
            unavailable_reason=(
                "Sensitivity scenarios unavailable because expected-demand FEFO projection "
                "could not run."
            ),
        )

    if not request.config.include_sensitivity_scenarios:
        return ScenarioWastageRange(
            available=False,
            low_demand_wastage=None,
            expected_demand_wastage=expected_projection.total_projected_wastage,
            high_demand_wastage=None,
            unavailable_reason="Sensitivity scenarios disabled by configuration.",
        )

    if request.forecast.demand_std is None:
        return ScenarioWastageRange(
            available=False,
            low_demand_wastage=None,
            expected_demand_wastage=expected_projection.total_projected_wastage,
            high_demand_wastage=None,
            unavailable_reason=(
                "Module 01 residual standard deviation (demand_std) is unavailable."
            ),
        )

    low_proj = simulate_fefo(
        batches=request.batches,
        daily_forecasts=request.forecast.daily_forecasts,
        as_of_date=request.forecast.as_of_date,
        simulation_end_date=simulation_end_date,
        demand_scenario=DemandScenario.LOW,
    )
    high_proj = simulate_fefo(
        batches=request.batches,
        daily_forecasts=request.forecast.daily_forecasts,
        as_of_date=request.forecast.as_of_date,
        simulation_end_date=simulation_end_date,
        demand_scenario=DemandScenario.HIGH,
    )

    return ScenarioWastageRange(
        available=True,
        low_demand_wastage=low_proj.total_projected_wastage,
        expected_demand_wastage=expected_projection.total_projected_wastage,
        high_demand_wastage=high_proj.total_projected_wastage,
        unavailable_reason=None,
    )
