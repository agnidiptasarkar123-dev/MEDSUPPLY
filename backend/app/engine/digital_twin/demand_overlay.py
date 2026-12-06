import datetime
from dataclasses import dataclass

from app.engine.digital_twin.events import (
    DemandShockEvent,
    FacilityDemandBehavior,
    FacilityDisruptionEvent,
    ScenarioEvent,
)
from app.engine.digital_twin.scenario import DemandOverlayConflictPolicy
from app.engine.digital_twin.snapshot import DigitalTwinSnapshot
from app.engine.digital_twin.validation import DigitalTwinValidationError
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    DailyForecastPoint,
    ForecastResponse,
    RiskTier,
)
from app.engine.forecasting.risk import (
    calculate_average_daily_demand,
    calculate_days_of_cover,
    calculate_stockout_date,
    classify_risk,
)


@dataclass(frozen=True, slots=True)
class ScenarioDemandPoint:
    """Single-day scenario-adjusted demand values derived deterministically from Module 01."""

    date: datetime.date
    facility_id: str
    medicine_id: str
    baseline_predicted_units: float
    scenario_predicted_units: float
    lower_prediction_bound: float
    upper_prediction_bound: float
    multiplier_applied: float
    facility_behavior_applied: FacilityDemandBehavior | None


def build_demand_schedule(
    *,
    snapshot: DigitalTwinSnapshot,
    ordered_events: tuple[ScenarioEvent, ...],
    sim_start: datetime.date,
    sim_end: datetime.date,
    conflict_policy: DemandOverlayConflictPolicy,
) -> tuple[
    dict[tuple[str, str, datetime.date], ScenarioDemandPoint],
    dict[tuple[str, str], ForecastResponse],
]:
    """Apply scenario demand multipliers & explicit facility behaviors onto Module 01 forecasts."""
    shocks_by_pair_day: dict[tuple[str, str, datetime.date], list[float]] = {}
    fac_dis_by_day: dict[tuple[str, datetime.date], FacilityDisruptionEvent] = {}

    for ev in ordered_events:
        if isinstance(ev, DemandShockEvent):
            days = (ev.end_date - ev.start_date).days + 1
            for off in range(days):
                dt = ev.start_date + datetime.timedelta(days=off)
                shocks_by_pair_day.setdefault((ev.facility_id, ev.medicine_id, dt), []).append(
                    ev.demand_multiplier
                )
        elif isinstance(ev, FacilityDisruptionEvent):
            days = (ev.end_date - ev.start_date).days + 1
            for off in range(days):
                dt = ev.start_date + datetime.timedelta(days=off)
                fac_dis_by_day[(ev.facility_id, dt)] = ev

    schedule: dict[tuple[str, str, datetime.date], ScenarioDemandPoint] = {}
    adjusted_forecasts: dict[tuple[str, str], ForecastResponse] = {}

    for fc in sorted(snapshot.forecasts, key=lambda x: (x.facility_id, x.medicine_id)):
        pair = (fc.facility_id, fc.medicine_id)
        points_by_date = {p.forecast_date: p for p in fc.daily_forecasts}
        total_days = (sim_end - sim_start).days + 1

        new_daily_points: list[DailyForecastPoint] = []
        for off in range(total_days):
            dt = sim_start + datetime.timedelta(days=off)
            base_pt = points_by_date.get(dt)
            if base_pt is None:
                raise DigitalTwinValidationError(
                    f"Missing baseline DailyForecastPoint for {pair} on {dt.isoformat()}; "
                    "demand extrapolation is forbidden."
                )

            shock_mults = shocks_by_pair_day.get((fc.facility_id, fc.medicine_id, dt), [])
            if (
                conflict_policy == DemandOverlayConflictPolicy.REJECT_CONFLICTS
                and len(shock_mults) > 1
            ):
                raise DigitalTwinValidationError(
                    f"Conflicting demand overlays on {pair} for {dt.isoformat()}."
                )

            combined_mult = 1.0
            for m in shock_mults:
                combined_mult *= m

            fac_ev = fac_dis_by_day.get((fc.facility_id, dt))
            behavior: FacilityDemandBehavior | None = None
            if fac_ev is not None:
                behavior = fac_ev.demand_behavior
                if behavior == FacilityDemandBehavior.SUPPRESS:
                    combined_mult = 0.0
                elif behavior == FacilityDemandBehavior.MULTIPLIED:
                    assert fac_ev.demand_multiplier is not None
                    combined_mult *= fac_ev.demand_multiplier

            scen_pred = max(0.0, base_pt.predicted_units * combined_mult)
            scen_low = max(0.0, base_pt.lower_prediction_bound * combined_mult)
            scen_high = max(0.0, base_pt.upper_prediction_bound * combined_mult)

            schedule[(fc.facility_id, fc.medicine_id, dt)] = ScenarioDemandPoint(
                date=dt,
                facility_id=fc.facility_id,
                medicine_id=fc.medicine_id,
                baseline_predicted_units=base_pt.predicted_units,
                scenario_predicted_units=scen_pred,
                lower_prediction_bound=scen_low,
                upper_prediction_bound=scen_high,
                multiplier_applied=combined_mult,
                facility_behavior_applied=behavior,
            )
            new_daily_points.append(
                DailyForecastPoint(
                    forecast_date=base_pt.forecast_date,
                    weekday=base_pt.weekday,
                    weekday_name=base_pt.weekday_name,
                    weekday_factor=base_pt.weekday_factor,
                    predicted_units=scen_pred,
                    lower_prediction_bound=scen_low,
                    upper_prediction_bound=scen_high,
                )
            )

        # Preserve full post-horizon forecast points only up to available dates for Module 01/03/04
        tail_points = [p for p in fc.daily_forecasts if p.forecast_date > sim_end]
        all_pts = tuple(new_daily_points) + tuple(tail_points)

        if fc.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA:
            avg_daily: float | None = None
            days_cover: float | None = None
            stockout_dt: datetime.date | None = None
            risk_tier = RiskTier.UNKNOWN
            low_b: float | None = None
            high_b: float | None = None
        else:
            avg_daily = (
                calculate_average_daily_demand(all_pts)
                if len(all_pts) >= 7
                else (sum(p.predicted_units for p in all_pts) / len(all_pts) if all_pts else None)
            )
            days_cover = calculate_days_of_cover(fc.usable_stock, avg_daily)
            stockout_dt, _ = calculate_stockout_date(fc.as_of_date, fc.usable_stock, days_cover)
            risk_tier = classify_risk(days_cover)
            if fc.demand_lower_bound is not None and fc.forecast_daily_demand:
                ratio = (avg_daily / fc.forecast_daily_demand) if avg_daily is not None else 1.0
                low_b = max(0.0, fc.demand_lower_bound * ratio)
            else:
                low_b = (
                    sum(p.lower_prediction_bound for p in all_pts[:7]) / min(7, len(all_pts))
                    if all_pts
                    else None
                )
            if fc.demand_upper_bound is not None and fc.forecast_daily_demand:
                ratio = (avg_daily / fc.forecast_daily_demand) if avg_daily is not None else 1.0
                high_b = max(0.0, fc.demand_upper_bound * ratio)
            else:
                high_b = (
                    sum(p.upper_prediction_bound for p in all_pts[:7]) / min(7, len(all_pts))
                    if all_pts
                    else None
                )

        adjusted_forecasts[pair] = fc.model_copy(
            update={
                "forecast_daily_demand": avg_daily,
                "demand_lower_bound": low_b,
                "demand_upper_bound": high_b,
                "days_of_cover": days_cover,
                "predicted_stockout_date": stockout_dt,
                "risk_tier": risk_tier,
                "daily_forecasts": all_pts,
                "forecast_horizon_days": len(all_pts),
            }
        )

    return schedule, adjusted_forecasts
