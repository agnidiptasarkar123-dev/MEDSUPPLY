import datetime

from app.engine.forecasting.domain import ConfidenceStatus, InventoryBatch
from app.engine.forecasting.inventory import calculate_usable_stock
from app.engine.procurement.demand import (
    calculate_lead_time_demand,
    calculate_target_cover_demand,
)
from app.engine.procurement.domain import (
    PostArrivalExpiryRisk,
    ProcurementAction,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    ProcurementNetworkSummary,
    ProcurementSuggestion,
    ScenarioComparison,
)
from app.engine.procurement.explanations import (
    build_deterministic_suggestion_id,
    build_procurement_reasoning_trace,
)
from app.engine.procurement.inbound import classify_inbound_supply
from app.engine.procurement.recommendations import (
    classify_procurement_action,
    has_sufficient_forecast_confidence,
)
from app.engine.procurement.reorder import calculate_inventory_position, calculate_reorder_point
from app.engine.procurement.safety_stock import calculate_procurement_safety_stock
from app.engine.procurement.scenarios import compute_procurement_scenarios
from app.engine.procurement.suppliers import select_primary_supplier
from app.engine.redistribution.domain import RedistributionSummary, TransferProposal


def extract_proposals_for_facility_medicine(
    *,
    redistribution_summary: RedistributionSummary,
    facility_id: str,
    medicine_id: str,
) -> tuple[TransferProposal, ...]:
    """Filter Module 03 transfer proposals targeting one facility-medicine pair."""
    return tuple(
        proposal
        for proposal in redistribution_summary.proposals
        if proposal.to_facility_id == facility_id and proposal.medicine_id == medicine_id
    )


def plan_facility_medicine_procurement(
    item: ProcurementFacilityMedicineInput,
) -> ProcurementSuggestion:
    """Generate one deterministic, advisory-only procurement suggestion."""
    as_of_date = item.forecast.as_of_date
    fac_id = item.facility.facility_id
    med_id = item.medicine.medicine_id
    config = item.config

    existing_batches = tuple(
        InventoryBatch(
            batch_id=batch.batch_id,
            quantity=batch.quantity,
            expiry_date=batch.expiry_date,
        )
        for batch in item.batches
    )
    usable_stock = calculate_usable_stock(existing_batches, as_of_date)

    warnings: list[str] = []
    if usable_stock != item.forecast.usable_stock:
        warnings.append(
            f"Batch usable stock ({usable_stock}) differs from forecast.usable_stock "
            f"({item.forecast.usable_stock}); batch-level total is authoritative for FEFO."
        )

    if not has_sufficient_forecast_confidence(
        item.forecast.confidence_status, config.minimum_forecast_confidence
    ):
        warnings.append(
            f"Forecast confidence {item.forecast.confidence_status.value} is below configured "
            f"minimum {config.minimum_forecast_confidence.value}."
        )

    primary_supplier, rejected_alternatives = select_primary_supplier(item.suppliers)
    if primary_supplier is None:
        inbound_classification = classify_inbound_supply(
            as_of_date=as_of_date,
            expected_arrival_cutoff=as_of_date,
            inbound_shipments=item.inbound_shipments,
            transfer_proposals=item.transfer_proposals,
        )
        warnings.extend(inbound_classification.warnings)
        warnings.append("No active supplier available for replenishment planning.")

        committed_inbound = (
            inbound_classification.confirmed_supplier_units_by_arrival
            + inbound_classification.approved_transfer_units_by_arrival
        )
        inventory_position = calculate_inventory_position(
            usable_on_hand=usable_stock,
            eligible_confirmed_inbound=committed_inbound,
            explicitly_reserved_stock=item.explicitly_reserved_stock,
        )
        scenarios = ScenarioComparison(
            baseline_order_quantity=None,
            committed_order_quantity=None,
            conditional_order_quantity=None,
            approved_transfer_inbound=inbound_classification.approved_transfer_units_by_arrival,
            confirmed_supplier_inbound=(inbound_classification.confirmed_supplier_units_by_arrival),
            pending_proposed_transfer_inbound=(
                inbound_classification.pending_proposed_units_by_arrival
            ),
        )
        action = classify_procurement_action(
            confidence_status=item.forecast.confidence_status,
            config=config,
            has_active_supplier=False,
            has_sufficient_horizon=False,
            stockout_before_arrival=False,
            order_calc=None,
            scenarios=scenarios,
            inventory_position=inventory_position,
            reorder_point=None,
            inbound_classification=inbound_classification,
        )
        trace = build_procurement_reasoning_trace(
            facility_id=fac_id,
            medicine_id=med_id,
            as_of_date=as_of_date,
            usable_stock=usable_stock,
            explicitly_reserved_stock=item.explicitly_reserved_stock,
            target_cover_days=config.target_cover_days,
            supplier=None,
            expected_arrival_date=None,
            lead_time_demand=None,
            safety_stock_result=None,
            reorder_point=None,
            inventory_position=inventory_position,
            target_cover_demand=None,
            projected_stock_at_receipt=None,
            stockout_before_arrival=False,
            uncovered_demand_before_arrival=0.0,
            order_calc=None,
            inbound_classification=inbound_classification,
            scenarios=scenarios,
            decision=action,
            warnings=warnings,
        )
        return ProcurementSuggestion(
            suggestion_id=build_deterministic_suggestion_id(
                as_of_date=as_of_date,
                facility_id=fac_id,
                medicine_id=med_id,
                supplier_id=None,
                action=action,
                final_order_quantity=None,
            ),
            facility_id=fac_id,
            medicine_id=med_id,
            supplier_id=None,
            as_of_date=as_of_date,
            lead_time_days=None,
            expected_arrival_date=None,
            suggested_order_date=None,
            latest_feasible_order_date=None,
            usable_stock=usable_stock,
            lead_time_demand=None,
            safety_stock=None,
            reorder_point=None,
            inventory_position=inventory_position,
            target_cover_demand=None,
            projected_stock_at_receipt=None,
            raw_order_quantity=None,
            final_order_quantity=None,
            minimum_order_quantity=None,
            order_multiple=None,
            maximum_order_quantity=None,
            uncovered_quantity=None,
            stockout_before_arrival=False,
            uncovered_demand_before_arrival=0.0,
            post_arrival_expiry_risk=PostArrivalExpiryRisk.UNKNOWN,
            scenarios=scenarios,
            procurement_action=action,
            confidence_status=item.forecast.confidence_status,
            reasoning_trace=trace,
            rejected_alternatives=rejected_alternatives,
        )

    expected_arrival_date = as_of_date + datetime.timedelta(days=primary_supplier.lead_time_days)
    inbound_classification = classify_inbound_supply(
        as_of_date=as_of_date,
        expected_arrival_cutoff=expected_arrival_date,
        inbound_shipments=item.inbound_shipments,
        transfer_proposals=item.transfer_proposals,
    )
    warnings.extend(inbound_classification.warnings)

    lead_time_demand = calculate_lead_time_demand(
        daily_forecasts=item.forecast.daily_forecasts,
        as_of_date=as_of_date,
        lead_time_days=primary_supplier.lead_time_days,
    )
    target_cover_demand = calculate_target_cover_demand(
        daily_forecasts=item.forecast.daily_forecasts,
        as_of_date=as_of_date,
        expected_arrival_date=expected_arrival_date,
        target_cover_days=config.target_cover_days,
    )
    safety_stock_result = calculate_procurement_safety_stock(
        facility_id=fac_id,
        medicine_id=med_id,
        as_of_date=as_of_date,
        lead_time_days=primary_supplier.lead_time_days,
        historical_records=item.historical_records,
        z_score=config.default_z_score,
        min_observations=config.min_safety_stock_observations,
        override=item.safety_stock_override,
    )
    safety_stock_units = safety_stock_result.safety_stock_units
    if safety_stock_units is None:
        warnings.append(safety_stock_result.explanation)

    if lead_time_demand is None or target_cover_demand is None or safety_stock_units is None:
        if lead_time_demand is None or target_cover_demand is None:
            warnings.append(
                f"Forecast horizon does not cover lead time ({primary_supplier.lead_time_days}d) "
                f"plus target cover ({config.target_cover_days}d)."
            )
        committed_inbound = (
            inbound_classification.confirmed_supplier_units_by_arrival
            + inbound_classification.approved_transfer_units_by_arrival
        )
        inventory_position = calculate_inventory_position(
            usable_on_hand=usable_stock,
            eligible_confirmed_inbound=committed_inbound,
            explicitly_reserved_stock=item.explicitly_reserved_stock,
        )
        reorder_point_partial = (
            calculate_reorder_point(
                lead_time_demand=lead_time_demand,
                safety_stock=safety_stock_units,
            )
            if lead_time_demand is not None and safety_stock_units is not None
            else None
        )
        scenarios = ScenarioComparison(
            baseline_order_quantity=None,
            committed_order_quantity=None,
            conditional_order_quantity=None,
            approved_transfer_inbound=inbound_classification.approved_transfer_units_by_arrival,
            confirmed_supplier_inbound=(inbound_classification.confirmed_supplier_units_by_arrival),
            pending_proposed_transfer_inbound=(
                inbound_classification.pending_proposed_units_by_arrival
            ),
        )
        action = classify_procurement_action(
            confidence_status=item.forecast.confidence_status,
            config=config,
            has_active_supplier=True,
            has_sufficient_horizon=False,
            stockout_before_arrival=False,
            order_calc=None,
            scenarios=scenarios,
            inventory_position=inventory_position,
            reorder_point=reorder_point_partial,
            inbound_classification=inbound_classification,
        )
        trace = build_procurement_reasoning_trace(
            facility_id=fac_id,
            medicine_id=med_id,
            as_of_date=as_of_date,
            usable_stock=usable_stock,
            explicitly_reserved_stock=item.explicitly_reserved_stock,
            target_cover_days=config.target_cover_days,
            supplier=primary_supplier,
            expected_arrival_date=expected_arrival_date,
            lead_time_demand=lead_time_demand,
            safety_stock_result=safety_stock_result,
            reorder_point=reorder_point_partial,
            inventory_position=inventory_position,
            target_cover_demand=target_cover_demand,
            projected_stock_at_receipt=None,
            stockout_before_arrival=False,
            uncovered_demand_before_arrival=0.0,
            order_calc=None,
            inbound_classification=inbound_classification,
            scenarios=scenarios,
            decision=action,
            warnings=warnings,
        )
        return ProcurementSuggestion(
            suggestion_id=build_deterministic_suggestion_id(
                as_of_date=as_of_date,
                facility_id=fac_id,
                medicine_id=med_id,
                supplier_id=primary_supplier.supplier_id,
                action=action,
                final_order_quantity=None,
            ),
            facility_id=fac_id,
            medicine_id=med_id,
            supplier_id=primary_supplier.supplier_id,
            as_of_date=as_of_date,
            lead_time_days=primary_supplier.lead_time_days,
            expected_arrival_date=expected_arrival_date,
            suggested_order_date=None,
            latest_feasible_order_date=None,
            usable_stock=usable_stock,
            lead_time_demand=lead_time_demand,
            safety_stock=safety_stock_units,
            reorder_point=reorder_point_partial,
            inventory_position=inventory_position,
            target_cover_demand=target_cover_demand,
            projected_stock_at_receipt=None,
            raw_order_quantity=None,
            final_order_quantity=None,
            minimum_order_quantity=primary_supplier.minimum_order_quantity,
            order_multiple=primary_supplier.order_multiple,
            maximum_order_quantity=primary_supplier.maximum_order_quantity,
            uncovered_quantity=None,
            stockout_before_arrival=False,
            uncovered_demand_before_arrival=0.0,
            post_arrival_expiry_risk=PostArrivalExpiryRisk.UNKNOWN,
            scenarios=scenarios,
            procurement_action=action,
            confidence_status=item.forecast.confidence_status,
            reasoning_trace=trace,
            rejected_alternatives=rejected_alternatives,
        )

    reorder_point = calculate_reorder_point(
        lead_time_demand=lead_time_demand,
        safety_stock=safety_stock_units,
    )
    scenario_analysis = compute_procurement_scenarios(
        usable_stock=usable_stock,
        explicitly_reserved_stock=item.explicitly_reserved_stock,
        reorder_point=reorder_point,
        safety_stock=safety_stock_units,
        target_cover_demand=target_cover_demand,
        forecast=item.forecast,
        existing_batches=existing_batches,
        inbound_classification=inbound_classification,
        supplier=primary_supplier,
        expected_arrival_date=expected_arrival_date,
    )
    committed = scenario_analysis.committed
    warnings.extend(committed.order_calculation.warnings)

    if item.forecast.confidence_status == ConfidenceStatus.LOW:
        warnings.append(
            "Forecast confidence is LOW; review demand volatility before authorizing order."
        )

    action = classify_procurement_action(
        confidence_status=item.forecast.confidence_status,
        config=config,
        has_active_supplier=True,
        has_sufficient_horizon=True,
        stockout_before_arrival=committed.arrival_projection.stockout_before_arrival,
        order_calc=committed.order_calculation,
        scenarios=scenario_analysis.comparison,
        inventory_position=committed.inventory_position,
        reorder_point=reorder_point,
        inbound_classification=inbound_classification,
    )

    if committed.order_calculation.final_order_quantity > 0:
        suggested_order_date: datetime.date | None = as_of_date
        if item.forecast.predicted_stockout_date is not None:
            latest_feasible_order_date: datetime.date | None = (
                item.forecast.predicted_stockout_date
                - datetime.timedelta(days=primary_supplier.lead_time_days)
            )
        else:
            latest_feasible_order_date = as_of_date
    else:
        suggested_order_date = None
        latest_feasible_order_date = None

    final_qty = committed.order_calculation.final_order_quantity
    trace = build_procurement_reasoning_trace(
        facility_id=fac_id,
        medicine_id=med_id,
        as_of_date=as_of_date,
        usable_stock=usable_stock,
        explicitly_reserved_stock=item.explicitly_reserved_stock,
        target_cover_days=config.target_cover_days,
        supplier=primary_supplier,
        expected_arrival_date=expected_arrival_date,
        lead_time_demand=lead_time_demand,
        safety_stock_result=safety_stock_result,
        reorder_point=reorder_point,
        inventory_position=committed.inventory_position,
        target_cover_demand=target_cover_demand,
        projected_stock_at_receipt=committed.arrival_projection.projected_stock_at_receipt,
        stockout_before_arrival=committed.arrival_projection.stockout_before_arrival,
        uncovered_demand_before_arrival=(
            committed.arrival_projection.uncovered_demand_before_arrival
        ),
        order_calc=committed.order_calculation,
        inbound_classification=inbound_classification,
        scenarios=scenario_analysis.comparison,
        decision=action,
        warnings=warnings,
    )

    return ProcurementSuggestion(
        suggestion_id=build_deterministic_suggestion_id(
            as_of_date=as_of_date,
            facility_id=fac_id,
            medicine_id=med_id,
            supplier_id=primary_supplier.supplier_id,
            action=action,
            final_order_quantity=final_qty,
        ),
        facility_id=fac_id,
        medicine_id=med_id,
        supplier_id=primary_supplier.supplier_id,
        as_of_date=as_of_date,
        lead_time_days=primary_supplier.lead_time_days,
        expected_arrival_date=expected_arrival_date,
        suggested_order_date=suggested_order_date,
        latest_feasible_order_date=latest_feasible_order_date,
        usable_stock=usable_stock,
        lead_time_demand=lead_time_demand,
        safety_stock=safety_stock_units,
        reorder_point=reorder_point,
        inventory_position=committed.inventory_position,
        target_cover_demand=target_cover_demand,
        projected_stock_at_receipt=committed.arrival_projection.projected_stock_at_receipt,
        raw_order_quantity=committed.order_calculation.raw_order_quantity,
        final_order_quantity=final_qty,
        minimum_order_quantity=primary_supplier.minimum_order_quantity,
        order_multiple=primary_supplier.order_multiple,
        maximum_order_quantity=primary_supplier.maximum_order_quantity,
        uncovered_quantity=committed.order_calculation.uncovered_quantity,
        stockout_before_arrival=committed.arrival_projection.stockout_before_arrival,
        uncovered_demand_before_arrival=(
            committed.arrival_projection.uncovered_demand_before_arrival
        ),
        post_arrival_expiry_risk=committed.order_calculation.post_arrival_expiry_risk,
        scenarios=scenario_analysis.comparison,
        procurement_action=action,
        confidence_status=item.forecast.confidence_status,
        reasoning_trace=trace,
        rejected_alternatives=rejected_alternatives,
    )


def plan_network_procurement(
    network_input: ProcurementNetworkInput,
) -> ProcurementNetworkSummary:
    """Evaluate all facility-medicine snapshots deterministically and aggregate totals."""
    ordered_items = sorted(
        network_input.items,
        key=lambda item: (item.facility.facility_id, item.medicine.medicine_id),
    )
    suggestions = tuple(plan_facility_medicine_procurement(item) for item in ordered_items)

    facilities_analysed = len({item.facility.facility_id for item in ordered_items})
    medicines_analysed = len({item.medicine.medicine_id for item in ordered_items})
    reorder_alert_count = sum(
        1
        for suggestion in suggestions
        if suggestion.procurement_action
        in (
            ProcurementAction.ORDER_NOW,
            ProcurementAction.REVIEW_TRANSFERS_BEFORE_ORDER,
            ProcurementAction.PARTIAL_SUPPLY_AVAILABLE,
            ProcurementAction.EMERGENCY_REVIEW_REQUIRED,
        )
    )
    emergency_review_count = sum(
        1
        for suggestion in suggestions
        if suggestion.procurement_action == ProcurementAction.EMERGENCY_REVIEW_REQUIRED
    )
    total_committed_order_units = sum(
        suggestion.final_order_quantity or 0 for suggestion in suggestions
    )
    total_conditional_order_units = sum(
        suggestion.scenarios.conditional_order_quantity or 0 for suggestion in suggestions
    )
    unresolved_shortage_count = sum(
        1
        for suggestion in suggestions
        if suggestion.stockout_before_arrival
        or (suggestion.uncovered_quantity is not None and suggestion.uncovered_quantity > 0.0)
    )
    data_review_required_count = sum(
        1
        for suggestion in suggestions
        if suggestion.procurement_action == ProcurementAction.DATA_REVIEW_REQUIRED
    )

    return ProcurementNetworkSummary(
        planning_as_of_date=network_input.as_of_date,
        facilities_analysed=facilities_analysed,
        medicines_analysed=medicines_analysed,
        reorder_alert_count=reorder_alert_count,
        emergency_review_count=emergency_review_count,
        total_committed_order_units=total_committed_order_units,
        total_conditional_order_units=total_conditional_order_units,
        unresolved_shortage_count=unresolved_shortage_count,
        data_review_required_count=data_review_required_count,
        suggestions=suggestions,
    )
