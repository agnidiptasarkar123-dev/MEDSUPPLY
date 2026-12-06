import datetime
from collections.abc import Sequence
from enum import StrEnum

from app.engine.expiry.domain import (
    BatchConsumptionAllocation,
    BatchSimulationOutcome,
    DailySimulationRecord,
    FEFOProjection,
)
from app.engine.expiry.validation import (
    ExpiryValidationError,
    has_complete_forecast_coverage,
    validate_daily_forecasts,
    validate_unique_batch_ids,
)
from app.engine.expiry.wastage import verify_inventory_conservation
from app.engine.forecasting.domain import DailyForecastPoint, InventoryBatch
from app.engine.forecasting.inventory import summarize_inventory
from app.engine.forecasting.validation import validate_date_value


class DemandScenario(StrEnum):
    """Forecast demand bound selector for FEFO simulation."""

    EXPECTED = "expected"
    LOW = "low"
    HIGH = "high"


def _select_demand(point: DailyForecastPoint, scenario: DemandScenario) -> float:
    if scenario == DemandScenario.LOW:
        return point.lower_prediction_bound
    if scenario == DemandScenario.HIGH:
        return point.upper_prediction_bound
    return point.predicted_units


def simulate_fefo(
    batches: Sequence[InventoryBatch],
    daily_forecasts: Sequence[DailyForecastPoint],
    as_of_date: datetime.date,
    simulation_end_date: datetime.date,
    demand_scenario: DemandScenario = DemandScenario.EXPECTED,
) -> FEFOProjection:
    """Run a deterministic First-Expiry-First-Out (FEFO) daily consumption simulation.

    Rules enforced:
    - Batches with ``expiry_date < as_of_date`` are excluded as already expired.
    - Usable batches are sorted once by ``(expiry_date, batch_id)`` ascending.
    - A batch is usable throughout its ``expiry_date``; any positive quantity remaining
      at the end of ``expiry_date`` becomes projected wastage and cannot participate in
      subsequent days' consumption.
    - Complete daily forecast coverage from ``as_of_date`` through ``simulation_end_date``
      inclusive is mandatory (missing forecast dates raise ``ExpiryValidationError``).
    - Input collections are never mutated.

    Args:
        batches: Sequence of ``InventoryBatch`` (or subclass) records.
        daily_forecasts: Chronological Module 01 daily forecast points.
        as_of_date: Snapshot reference date and simulation start date.
        simulation_end_date: Inclusive simulation end date.
        demand_scenario: Which forecast bound to simulate (default ``EXPECTED``).

    Returns:
        Immutable ``FEFOProjection`` containing daily ledger, batch outcomes, and totals.

    Raises:
        ExpiryValidationError: If inputs are invalid or forecast coverage is incomplete.
        ExpiryInvariantError: If inventory conservation fails.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    end_date = validate_date_value(simulation_end_date, "simulation_end_date")
    if end_date < ref_date:
        raise ExpiryValidationError(
            f"simulation_end_date {end_date.isoformat()} cannot precede "
            f"as_of_date {ref_date.isoformat()}."
        )

    validated_batches = validate_unique_batch_ids(batches)
    validated_forecasts = validate_daily_forecasts(daily_forecasts, ref_date)
    is_complete, missing_dates = has_complete_forecast_coverage(
        validated_forecasts,
        as_of_date=ref_date,
        simulation_end_date=end_date,
    )
    if not is_complete:
        raise ExpiryValidationError(
            f"Incomplete forecast coverage from {ref_date.isoformat()} to "
            f"{end_date.isoformat()}: missing {len(missing_dates)} date(s), "
            f"first missing {missing_dates[0].isoformat()}."
        )

    inventory_summary = summarize_inventory(validated_batches, ref_date)
    demand_by_date = {
        point.forecast_date: _select_demand(point, demand_scenario)
        for point in validated_forecasts
        if ref_date <= point.forecast_date <= end_date
    }

    already_expired = sorted(
        (b for b in validated_batches if b.expiry_date < ref_date),
        key=lambda b: (b.expiry_date, b.batch_id),
    )
    usable_batches = sorted(
        (b for b in validated_batches if b.expiry_date >= ref_date),
        key=lambda b: (b.expiry_date, b.batch_id),
    )

    n_usable = len(usable_batches)
    remaining = [float(b.quantity) for b in usable_batches]
    batch_consumed = [0.0] * n_usable
    batch_wasted = [0.0] * n_usable

    active_idx = 0
    total_expected_demand = 0.0
    total_consumed = 0.0
    total_wasted = 0.0
    total_unmet = 0.0
    daily_ledger: list[DailySimulationRecord] = []

    total_days = (end_date - ref_date).days + 1
    for offset in range(total_days):
        current_date = ref_date + datetime.timedelta(days=offset)
        expected_demand = demand_by_date[current_date]
        total_expected_demand += expected_demand

        available_before = sum(remaining[idx] for idx in range(active_idx, n_usable))
        demand_left = expected_demand
        consumed_today = 0.0
        allocations: list[BatchConsumptionAllocation] = []

        while active_idx < n_usable and demand_left > 0.0:
            if remaining[active_idx] <= 0.0:
                active_idx += 1
                continue
            take = min(remaining[active_idx], demand_left)
            remaining[active_idx] -= take
            demand_left -= take
            consumed_today += take
            batch_consumed[active_idx] += take
            allocations.append(
                BatchConsumptionAllocation(
                    batch_id=usable_batches[active_idx].batch_id,
                    expiry_date=usable_batches[active_idx].expiry_date,
                    quantity_consumed=take,
                    remaining_after_consumption=remaining[active_idx],
                )
            )
            if remaining[active_idx] <= 0.0:
                active_idx += 1

        unmet_today = demand_left
        total_consumed += consumed_today
        total_unmet += unmet_today

        expired_today = 0.0
        while active_idx < n_usable and usable_batches[active_idx].expiry_date <= current_date:
            wasted = remaining[active_idx]
            batch_wasted[active_idx] = wasted
            expired_today += wasted
            remaining[active_idx] = 0.0
            active_idx += 1
        total_wasted += expired_today

        available_after = sum(remaining[idx] for idx in range(active_idx, n_usable))
        daily_ledger.append(
            DailySimulationRecord(
                forecast_date=current_date,
                expected_demand=expected_demand,
                actual_projected_consumption=consumed_today,
                unmet_demand=unmet_today,
                inventory_available_before_consumption=available_before,
                inventory_remaining_after_consumption=available_after,
                expired_at_end_of_day=expired_today,
                batches_consumed=tuple(allocations),
            )
        )

    closing_inventory = sum(remaining[idx] for idx in range(active_idx, n_usable))
    outcomes: list[BatchSimulationOutcome] = [
        BatchSimulationOutcome(
            batch_id=batch.batch_id,
            expiry_date=batch.expiry_date,
            original_quantity=batch.quantity,
            is_already_expired=False,
            projected_consumed=batch_consumed[idx],
            projected_wastage=batch_wasted[idx],
            closing_usable_quantity=remaining[idx],
        )
        for idx, batch in enumerate(usable_batches)
    ]
    outcomes.extend(
        BatchSimulationOutcome(
            batch_id=batch.batch_id,
            expiry_date=batch.expiry_date,
            original_quantity=batch.quantity,
            is_already_expired=True,
            projected_consumed=0.0,
            projected_wastage=0.0,
            closing_usable_quantity=0.0,
        )
        for batch in already_expired
    )

    projection = FEFOProjection(
        as_of_date=ref_date,
        simulation_start_date=ref_date,
        simulation_end_date=end_date,
        opening_usable_inventory=inventory_summary.usable_stock,
        already_expired_inventory=inventory_summary.expired_stock,
        total_expected_demand=total_expected_demand,
        total_projected_consumption=total_consumed,
        total_projected_wastage=total_wasted,
        total_unmet_demand=total_unmet,
        closing_usable_inventory=closing_inventory,
        batch_outcomes=tuple(outcomes),
        daily_ledger=tuple(daily_ledger),
    )
    verify_inventory_conservation(projection)
    return projection
