import datetime
import hashlib
from collections.abc import Sequence

from app.engine.procurement.domain import (
    InboundClassificationResult,
    OrderQuantityCalculation,
    ProcurementAction,
    ProcurementReasoningTrace,
    ProcurementTraceCalculations,
    ProcurementTraceInbound,
    ProcurementTraceInputs,
    ScenarioComparison,
    SupplierOption,
)
from app.engine.redistribution.domain import SafetyStockResult


def build_deterministic_suggestion_id(
    *,
    as_of_date: datetime.date,
    facility_id: str,
    medicine_id: str,
    supplier_id: str | None,
    action: ProcurementAction,
    final_order_quantity: int | None,
) -> str:
    """Return a stable, cross-process SHA-256 suggestion identifier."""
    supplier_part = supplier_id if supplier_id is not None else "NONE"
    qty_part = str(final_order_quantity) if final_order_quantity is not None else "NONE"
    payload = "|".join(
        [
            as_of_date.isoformat(),
            facility_id,
            medicine_id,
            supplier_part,
            action.value,
            qty_part,
        ]
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16].upper()
    return f"PROC-{digest}"


def build_procurement_reasoning_trace(
    *,
    facility_id: str,
    medicine_id: str,
    as_of_date: datetime.date,
    usable_stock: int,
    explicitly_reserved_stock: int,
    target_cover_days: int,
    supplier: SupplierOption | None,
    expected_arrival_date: datetime.date | None,
    lead_time_demand: float | None,
    safety_stock_result: SafetyStockResult | None,
    reorder_point: float | None,
    inventory_position: int,
    target_cover_demand: float | None,
    projected_stock_at_receipt: float | None,
    stockout_before_arrival: bool,
    uncovered_demand_before_arrival: float,
    order_calc: OrderQuantityCalculation | None,
    inbound_classification: InboundClassificationResult,
    scenarios: ScenarioComparison,
    decision: ProcurementAction,
    warnings: Sequence[str],
) -> ProcurementReasoningTrace:
    """Build a numeric, auditable procurement reasoning trace without fabrication."""
    lead_time_days = supplier.lead_time_days if supplier is not None else None
    supplier_id = supplier.supplier_id if supplier is not None else None
    safety_stock_units = (
        safety_stock_result.safety_stock_units if safety_stock_result is not None else None
    )

    if (
        supplier is not None
        and expected_arrival_date is not None
        and lead_time_demand is not None
        and target_cover_demand is not None
    ):
        cover_end = expected_arrival_date + datetime.timedelta(days=target_cover_days - 1)
        demand_window_explanation = (
            f"Lead-time demand over [{as_of_date.isoformat()}, "
            f"{(expected_arrival_date - datetime.timedelta(days=1)).isoformat()}] "
            f"({lead_time_days}d) = {lead_time_demand:.2f} units; target-cover demand over "
            f"[{expected_arrival_date.isoformat()}, {cover_end.isoformat()}] "
            f"({target_cover_days}d) = {target_cover_demand:.2f} units."
        )
    else:
        demand_window_explanation = (
            "Demand windows could not be evaluated because either no active supplier is "
            "available or Module 01 forecast horizon is shorter than required."
        )

    if safety_stock_result is not None and safety_stock_units is not None:
        safety_stock_explanation = (
            f"Safety stock = {safety_stock_units} units "
            f"(status={safety_stock_result.status.value}, z={safety_stock_result.z_score:.3f}, "
            f"observations={safety_stock_result.observation_count})."
        )
    elif safety_stock_result is not None:
        safety_stock_explanation = (
            f"Safety stock unknown ({safety_stock_result.status.value}): "
            f"{safety_stock_result.explanation}"
        )
    else:
        safety_stock_explanation = (
            "Safety stock not calculated because no active supplier lead time is available."
        )

    if reorder_point is not None:
        committed_inbound = (
            inbound_classification.confirmed_supplier_units_by_arrival
            + inbound_classification.approved_transfer_units_by_arrival
        )
        reorder_and_position_explanation = (
            f"Reorder point = {reorder_point:.2f} units; inventory position = {inventory_position} "
            f"(usable_on_hand={usable_stock} + committed_inbound={committed_inbound}"
            f" - reserved={explicitly_reserved_stock})."
        )
    else:
        reorder_and_position_explanation = (
            f"Reorder point unavailable without active supplier; baseline inventory position = "
            f"{inventory_position} units."
        )

    if projected_stock_at_receipt is not None and expected_arrival_date is not None:
        fefo_projection_explanation = (
            f"FEFO projection at arrival ({expected_arrival_date.isoformat()}) = "
            f"{projected_stock_at_receipt:.2f} surviving units; "
            f"pre-arrival stockout={stockout_before_arrival} "
            f"(uncovered demand={uncovered_demand_before_arrival:.2f} units)."
        )
    else:
        fefo_projection_explanation = (
            "FEFO stock-at-arrival projection skipped due to missing supplier lead time or horizon."
        )

    if order_calc is not None and supplier is not None:
        order_rounding_explanation = (
            f"Raw order need = {order_calc.raw_order_quantity:.2f} units -> "
            f"multiple ({supplier.order_multiple}) = {order_calc.rounded_after_multiple} -> "
            f"MOQ ({supplier.minimum_order_quantity}, enforced={order_calc.moq_enforced}) -> "
            f"final advisory order = {order_calc.final_order_quantity} units "
            f"(uncovered={order_calc.uncovered_quantity:.2f}, "
            f"expiry_risk={order_calc.post_arrival_expiry_risk.value})."
        )
        cap_text = (
            str(supplier.maximum_order_quantity)
            if supplier.maximum_order_quantity is not None
            else "unbounded"
        )
        supplier_constraints_explanation = (
            f"Selected supplier {supplier.supplier_id!r} (lead_time={supplier.lead_time_days}d, "
            f"MOQ={supplier.minimum_order_quantity}, multiple={supplier.order_multiple}, "
            f"max_cap={cap_text}, partial_fulfilment={order_calc.partial_fulfilment}). "
            f"Scenario A (baseline)={scenarios.baseline_order_quantity}, "
            f"Scenario B (committed)={scenarios.committed_order_quantity}, "
            f"Scenario C (conditional)={scenarios.conditional_order_quantity}."
        )
    else:
        order_rounding_explanation = "No order rounding performed because inputs require review."
        supplier_constraints_explanation = (
            "No eligible supplier satisfied active catalog requirements."
        )

    return ProcurementReasoningTrace(
        facility_id=facility_id,
        medicine_id=medicine_id,
        supplier_id=supplier_id,
        inputs=ProcurementTraceInputs(
            usable_stock=usable_stock,
            supplier_lead_time_days=lead_time_days,
            target_cover_days=target_cover_days,
        ),
        calculations=ProcurementTraceCalculations(
            lead_time_demand=lead_time_demand,
            safety_stock=safety_stock_units,
            reorder_point=reorder_point,
            target_cover_demand=target_cover_demand,
            projected_stock_at_arrival=projected_stock_at_receipt,
            raw_order_quantity=order_calc.raw_order_quantity if order_calc is not None else None,
            final_order_quantity=(
                order_calc.final_order_quantity if order_calc is not None else None
            ),
        ),
        inbound=ProcurementTraceInbound(
            confirmed_inbound=inbound_classification.confirmed_supplier_units_by_arrival,
            approved_transfer_inbound=inbound_classification.approved_transfer_units_by_arrival,
            proposed_transfer_inbound=inbound_classification.pending_proposed_units_by_arrival,
        ),
        scenarios=scenarios,
        decision=decision,
        demand_window_explanation=demand_window_explanation,
        safety_stock_explanation=safety_stock_explanation,
        reorder_and_position_explanation=reorder_and_position_explanation,
        fefo_projection_explanation=fefo_projection_explanation,
        order_rounding_explanation=order_rounding_explanation,
        supplier_constraints_explanation=supplier_constraints_explanation,
        data_quality_warnings=tuple(dict.fromkeys(warnings)),
    )
