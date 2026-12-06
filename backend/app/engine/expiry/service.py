from collections.abc import Sequence

from app.engine.expiry.domain import (
    BatchExpiryResult,
    BatchReasoningTrace,
    BatchTraceInputs,
    ExpiringBatchAlert,
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    FacilityMedicineExpirySummary,
    FEFOProjection,
    SupplierReturnPolicy,
)
from app.engine.expiry.fefo import simulate_fefo
from app.engine.expiry.projection import (
    evaluate_forecast_readiness,
    run_wastage_sensitivity_scenarios,
)
from app.engine.expiry.recommendations import (
    build_batch_recommendation,
    detect_expiring_batches,
)
from app.engine.expiry.risk import aggregate_overall_expiry_risk, classify_expiry_risk
from app.engine.expiry.wastage import calculate_batch_wastage_percentage, calculate_wastage_rate
from app.engine.forecasting.domain import ForecastInput
from app.engine.forecasting.inventory import summarize_inventory
from app.engine.forecasting.service import forecast_facility_medicine


def analyze_facility_medicine_expiry(request: ExpiryInput) -> FacilityMedicineExpirySummary:
    """Execute batch-level FEFO expiry intelligence for one facility-medicine snapshot.

    Consumes Module 01 ``ForecastResponse`` without duplicating demand forecasting,
    preserves full internal precision, enforces inventory conservation, and derives all
    aggregate totals directly from batch-level simulation outcomes.

    Args:
        request: Validated, immutable ``ExpiryInput`` contract.

    Returns:
        Immutable ``FacilityMedicineExpirySummary`` with batch results and sensitivity bounds.
    """
    as_of_date = request.forecast.as_of_date
    readiness = evaluate_forecast_readiness(request)
    simulation_end_date = readiness.simulation_end_date
    inventory_summary = summarize_inventory(request.batches, as_of_date)

    projection: FEFOProjection | None = None
    outcome_by_batch_id = {}
    if readiness.is_ready:
        projection = simulate_fefo(
            batches=request.batches,
            daily_forecasts=request.forecast.daily_forecasts,
            as_of_date=as_of_date,
            simulation_end_date=simulation_end_date,
        )
        outcome_by_batch_id = {o.batch_id: o for o in projection.batch_outcomes}

    sorted_input_batches = sorted(
        request.batches,
        key=lambda b: (b.expiry_date, b.batch_id),
    )

    batch_results: list[BatchExpiryResult] = []
    for batch in sorted_input_batches:
        days_until_expiry = (batch.expiry_date - as_of_date).days
        within_window = 0 <= days_until_expiry <= request.config.expiry_window_days
        is_already_expired = days_until_expiry < 0

        if is_already_expired:
            projected_consumed: float | None = 0.0
            projected_wastage: float | None = 0.0
            closing_qty: float | None = 0.0
        elif projection is None:
            projected_consumed = None
            projected_wastage = None
            closing_qty = None
        else:
            outcome = outcome_by_batch_id[batch.batch_id]
            projected_consumed = outcome.projected_consumed
            projected_wastage = outcome.projected_wastage
            closing_qty = outcome.closing_usable_quantity

        wastage_pct = (
            None
            if is_already_expired
            else calculate_batch_wastage_percentage(projected_wastage, batch.quantity)
        )
        expiry_risk = classify_expiry_risk(
            days_until_expiry=days_until_expiry,
            projected_wastage=projected_wastage,
            config=request.config,
        )
        recommendation = build_batch_recommendation(
            facility_id=request.facility.facility_id,
            medicine=request.medicine,
            batch_id=batch.batch_id,
            original_quantity=batch.quantity,
            days_until_expiry=days_until_expiry,
            projected_consumed=projected_consumed,
            projected_wastage=projected_wastage,
            expiry_risk=expiry_risk,
            confidence_status=request.forecast.confidence_status,
            config=request.config,
            supplier_return_policy=request.supplier_return_policy,
        )
        trace = BatchReasoningTrace(
            batch_id=batch.batch_id,
            inputs=BatchTraceInputs(
                initial_quantity=batch.quantity,
                expiry_date=batch.expiry_date,
                as_of_date=as_of_date,
                days_until_expiry=days_until_expiry,
            ),
            method="FEFO",
            forecast_source="Module 01",
            forecast_dates_considered=(
                f"{as_of_date.isoformat()} through {simulation_end_date.isoformat()} inclusive"
            ),
            forecast_demand_used=(
                f"7-day average forecast_daily_demand = "
                f"{request.forecast.forecast_daily_demand:.4f} {request.medicine.unit}/day"
                if request.forecast.forecast_daily_demand is not None
                else "Unavailable (insufficient forecast confidence or incomplete horizon)"
            ),
            batch_ordering_rule=(
                "Sorted usable batches (expiry_date >= as_of_date) by "
                "(expiry_date ASC, batch_id ASC)."
            ),
            consumption_allocation=(
                "Excluded from FEFO simulation because batch is already expired."
                if is_already_expired
                else (
                    "Skipped due to incomplete or low-confidence forecast."
                    if projected_consumed is None
                    else f"Allocated {projected_consumed:.4f} {request.medicine.unit} "
                    "to FEFO demand prior to expiry."
                )
            ),
            expiry_day_treatment=(
                f"Batch usable through end of {batch.expiry_date.isoformat()}; "
                "remaining stock after expiry-day demand becomes projected wastage."
            ),
            projected_consumption=projected_consumed,
            remaining_at_expiry=projected_wastage,
            expiry_risk=expiry_risk,
            recommended_action=recommendation.recommendation_type,
            decision_reason=recommendation.reason,
            uncertainty_warnings=readiness.warnings,
        )
        batch_results.append(
            BatchExpiryResult(
                facility_id=request.facility.facility_id,
                facility_name=request.facility.facility_name,
                medicine_id=request.medicine.medicine_id,
                medicine_name=request.medicine.medicine_name,
                unit=request.medicine.unit,
                batch_id=batch.batch_id,
                as_of_date=as_of_date,
                expiry_date=batch.expiry_date,
                days_until_expiry=days_until_expiry,
                within_expiry_window=within_window,
                original_quantity=batch.quantity,
                projected_consumed=projected_consumed,
                projected_wastage=projected_wastage,
                projected_wastage_percentage=wastage_pct,
                closing_usable_quantity=closing_qty,
                expiry_risk=expiry_risk,
                confidence_status=request.forecast.confidence_status,
                recommendation=recommendation,
                data_quality_warnings=readiness.warnings,
                reasoning_trace=trace,
            )
        )

    batch_tuple = tuple(batch_results)
    usable_results = [r for r in batch_tuple if r.expiry_date >= as_of_date]

    if projection is None:
        projected_consumption_total: float | None = None
        total_wastage: float | None = None
        closing_usable_total: float | None = None
        total_unmet: float | None = None
    else:
        projected_consumption_total = sum(
            r.projected_consumed for r in usable_results if r.projected_consumed is not None
        )
        total_wastage = sum(
            r.projected_wastage for r in usable_results if r.projected_wastage is not None
        )
        closing_usable_total = sum(
            r.closing_usable_quantity
            for r in usable_results
            if r.closing_usable_quantity is not None
        )
        total_unmet = projection.total_unmet_demand

    wastage_rate = calculate_wastage_rate(total_wastage, inventory_summary.usable_stock)
    expiring_batch_count = sum(
        1 for r in batch_tuple if r.within_expiry_window and r.original_quantity > 0
    )
    at_risk_batch_count = sum(
        1
        for r in batch_tuple
        if r.expiry_risk in (ExpiryRiskTier.CRITICAL, ExpiryRiskTier.HIGH, ExpiryRiskTier.MEDIUM)
    )
    overall_status = aggregate_overall_expiry_risk(
        [r.expiry_risk for r in batch_tuple if r.original_quantity > 0],
        forecast_ready=readiness.is_ready,
    )
    sensitivity = run_wastage_sensitivity_scenarios(
        request=request,
        simulation_end_date=simulation_end_date,
        expected_projection=projection,
    )

    return FacilityMedicineExpirySummary(
        facility_id=request.facility.facility_id,
        facility_name=request.facility.facility_name,
        medicine_id=request.medicine.medicine_id,
        medicine_name=request.medicine.medicine_name,
        unit=request.medicine.unit,
        as_of_date=as_of_date,
        opening_usable_inventory=inventory_summary.usable_stock,
        already_expired_inventory=inventory_summary.expired_stock,
        projected_consumption=projected_consumption_total,
        total_projected_wastage=total_wastage,
        closing_usable_inventory=closing_usable_total,
        total_unmet_demand=total_unmet,
        wastage_rate=wastage_rate,
        expiring_batch_count=expiring_batch_count,
        at_risk_batch_count=at_risk_batch_count,
        overall_expiry_status=overall_status,
        confidence_status=request.forecast.confidence_status,
        simulation_period=(as_of_date, simulation_end_date),
        sensitivity_scenarios=sensitivity,
        data_quality_warnings=readiness.warnings,
        batch_results=batch_tuple,
    )


def analyze_expiry_from_forecast_input(
    forecast_input: ForecastInput,
    *,
    minimum_remaining_shelf_life_for_transfer: int = 14,
    config: ExpiryConfig | None = None,
    supplier_return_policy: SupplierReturnPolicy | None = None,
) -> FacilityMedicineExpirySummary:
    """Run Module 01 forecasting with a 31+ day horizon and execute Module 02 expiry analysis.

    Automatically ensures Module 01 produces at least ``effective_horizon_days + 1``
    daily forecasts so the full inclusive expiry window is covered without extrapolation.

    Args:
        forecast_input: Validated Module 01 ``ForecastInput`` contract.
        minimum_remaining_shelf_life_for_transfer: Minimum shelf life for transfer candidates.
        config: Optional ``ExpiryConfig`` overrides.
        supplier_return_policy: Optional explicit supplier return policy.

    Returns:
        Complete ``FacilityMedicineExpirySummary`` for the facility-medicine snapshot.
    """
    active_config = config if config is not None else ExpiryConfig()
    required_forecast_days = active_config.effective_horizon_days + 1
    adjusted_forecast_input = (
        forecast_input
        if forecast_input.forecast_horizon_days >= required_forecast_days
        else ForecastInput(
            facility=forecast_input.facility,
            medicine=forecast_input.medicine,
            as_of_date=forecast_input.as_of_date,
            consumption_history=forecast_input.consumption_history,
            inventory_batches=forecast_input.inventory_batches,
            forecast_horizon_days=required_forecast_days,
            alpha=forecast_input.alpha,
        )
    )
    forecast_response = forecast_facility_medicine(adjusted_forecast_input)

    owned_batches = tuple(
        ExpiryBatch(
            batch_id=batch.batch_id,
            facility_id=forecast_input.facility.facility_id,
            medicine_id=forecast_input.medicine.medicine_id,
            quantity=batch.quantity,
            expiry_date=batch.expiry_date,
        )
        for batch in forecast_input.inventory_batches
    )
    expiry_medicine = ExpiryMedicineInfo(
        medicine_id=forecast_input.medicine.medicine_id,
        medicine_name=forecast_input.medicine.medicine_name,
        unit=forecast_input.medicine.unit,
        criticality=forecast_input.medicine.criticality,
        minimum_remaining_shelf_life_for_transfer=minimum_remaining_shelf_life_for_transfer,
    )
    expiry_input = ExpiryInput(
        facility=forecast_input.facility,
        medicine=expiry_medicine,
        batches=owned_batches,
        forecast=forecast_response,
        config=active_config,
        supplier_return_policy=supplier_return_policy,
    )
    return analyze_facility_medicine_expiry(expiry_input)


def analyze_expiry_batch(
    requests: Sequence[ExpiryInput],
) -> tuple[FacilityMedicineExpirySummary, ...]:
    """Run deterministic expiry analysis across multiple facility-medicine snapshots.

    Args:
        requests: Sequence of validated ``ExpiryInput`` snapshots.

    Returns:
        Tuple of ``FacilityMedicineExpirySummary`` objects preserving input order.
    """
    return tuple(analyze_facility_medicine_expiry(request) for request in requests)


def detect_expiring_batches_across_summaries(
    summaries: Sequence[FacilityMedicineExpirySummary],
    *,
    expiry_window_days: int = 30,
    include_zero_quantity: bool = False,
) -> tuple[ExpiringBatchAlert, ...]:
    """Collect and deterministically sort expiring-batch alerts across multiple summaries.

    Args:
        summaries: Sequence of ``FacilityMedicineExpirySummary`` outputs.
        expiry_window_days: Forward inclusive window in days (default 30).
        include_zero_quantity: Whether to include depleted zero-quantity batches.

    Returns:
        Sorted tuple of ``ExpiringBatchAlert`` records across all facilities/medicines.
    """
    all_results = [result for summary in summaries for result in summary.batch_results]
    return detect_expiring_batches(
        all_results,
        expiry_window_days=expiry_window_days,
        include_zero_quantity=include_zero_quantity,
    )
