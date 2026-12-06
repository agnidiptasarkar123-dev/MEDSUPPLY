import datetime
from collections.abc import Sequence
from dataclasses import dataclass

from app.engine.forecasting.domain import ForecastResponse, InventoryBatch
from app.engine.procurement.domain import (
    InboundClassificationResult,
    InboundShipment,
    OrderQuantityCalculation,
    ScenarioComparison,
    SupplierOption,
)
from app.engine.procurement.inventory_position import (
    ArrivalInventoryProjection,
    project_stock_at_supplier_arrival,
)
from app.engine.procurement.order_quantity import calculate_order_quantity
from app.engine.procurement.reorder import calculate_inventory_position, is_reorder_triggered


@dataclass(frozen=True, slots=True)
class SingleScenarioOutcome:
    """Complete FEFO, inventory position, and order calculation for one scenario."""

    inventory_position: int
    reorder_triggered: bool
    arrival_projection: ArrivalInventoryProjection
    raw_order_quantity: float
    order_calculation: OrderQuantityCalculation


@dataclass(frozen=True, slots=True)
class ThreeScenarioAnalysis:
    """Detailed evaluation across Baseline (A), Committed (B), and Conditional (C)."""

    baseline: SingleScenarioOutcome
    committed: SingleScenarioOutcome
    conditional: SingleScenarioOutcome
    comparison: ScenarioComparison


def _evaluate_one_scenario(
    *,
    usable_stock: int,
    eligible_inbound_units: int,
    explicitly_reserved_stock: int,
    reorder_point: float,
    safety_stock: int,
    target_cover_demand: float,
    forecast: ForecastResponse,
    existing_batches: Sequence[InventoryBatch],
    scenario_shipments: Sequence[InboundShipment],
    supplier: SupplierOption,
    expected_arrival_date: datetime.date,
) -> SingleScenarioOutcome:
    """Run FEFO arrival projection, reorder trigger check, and constrained order sizing."""
    inventory_position = calculate_inventory_position(
        usable_on_hand=usable_stock,
        eligible_confirmed_inbound=eligible_inbound_units,
        explicitly_reserved_stock=explicitly_reserved_stock,
    )
    projection = project_stock_at_supplier_arrival(
        forecast=forecast,
        existing_batches=existing_batches,
        inbound_shipments=scenario_shipments,
        expected_arrival_date=expected_arrival_date,
        explicitly_reserved_stock=explicitly_reserved_stock,
    )

    triggered = (
        is_reorder_triggered(inventory_position=inventory_position, reorder_point=reorder_point)
        or projection.stockout_before_arrival
        or projection.projected_stock_at_receipt < safety_stock
    )
    if triggered:
        order_up_to_at_arrival = target_cover_demand + safety_stock
        raw_order_quantity = max(
            0.0, order_up_to_at_arrival - projection.projected_stock_at_receipt
        )
    else:
        raw_order_quantity = 0.0

    order_calc = calculate_order_quantity(
        raw_order_quantity=raw_order_quantity,
        supplier=supplier,
        expected_arrival_date=expected_arrival_date,
        forecast=forecast,
        surviving_batches_at_receipt=projection.surviving_batches_at_receipt,
    )
    return SingleScenarioOutcome(
        inventory_position=inventory_position,
        reorder_triggered=triggered,
        arrival_projection=projection,
        raw_order_quantity=order_calc.raw_order_quantity,
        order_calculation=order_calc,
    )


def compute_procurement_scenarios(
    *,
    usable_stock: int,
    explicitly_reserved_stock: int,
    reorder_point: float,
    safety_stock: int,
    target_cover_demand: float,
    forecast: ForecastResponse,
    existing_batches: Sequence[InventoryBatch],
    inbound_classification: InboundClassificationResult,
    supplier: SupplierOption,
    expected_arrival_date: datetime.date,
) -> ThreeScenarioAnalysis:
    """Compute Scenarios A (Baseline), B (Committed), and C (Conditional).

    Formula for ``raw_order_quantity`` when replenishment triggers
    (``inventory_position <= reorder_point``, pre-arrival stockout, or FEFO-eroded
    arrival stock ``< safety_stock``):
    ``max(0.0, target_cover_demand + safety_stock - projected_stock_at_receipt)``.
    """
    baseline = _evaluate_one_scenario(
        usable_stock=usable_stock,
        eligible_inbound_units=inbound_classification.confirmed_supplier_units_by_arrival,
        explicitly_reserved_stock=explicitly_reserved_stock,
        reorder_point=reorder_point,
        safety_stock=safety_stock,
        target_cover_demand=target_cover_demand,
        forecast=forecast,
        existing_batches=existing_batches,
        scenario_shipments=inbound_classification.confirmed_supplier_shipments,
        supplier=supplier,
        expected_arrival_date=expected_arrival_date,
    )

    committed_shipments = (
        inbound_classification.confirmed_supplier_shipments
        + inbound_classification.approved_transfer_shipments
    )
    committed_units = (
        inbound_classification.confirmed_supplier_units_by_arrival
        + inbound_classification.approved_transfer_units_by_arrival
    )
    committed = _evaluate_one_scenario(
        usable_stock=usable_stock,
        eligible_inbound_units=committed_units,
        explicitly_reserved_stock=explicitly_reserved_stock,
        reorder_point=reorder_point,
        safety_stock=safety_stock,
        target_cover_demand=target_cover_demand,
        forecast=forecast,
        existing_batches=existing_batches,
        scenario_shipments=committed_shipments,
        supplier=supplier,
        expected_arrival_date=expected_arrival_date,
    )

    conditional_shipments = committed_shipments + inbound_classification.proposed_transfer_shipments
    conditional_units = committed_units + inbound_classification.pending_proposed_units_by_arrival
    conditional = _evaluate_one_scenario(
        usable_stock=usable_stock,
        eligible_inbound_units=conditional_units,
        explicitly_reserved_stock=explicitly_reserved_stock,
        reorder_point=reorder_point,
        safety_stock=safety_stock,
        target_cover_demand=target_cover_demand,
        forecast=forecast,
        existing_batches=existing_batches,
        scenario_shipments=conditional_shipments,
        supplier=supplier,
        expected_arrival_date=expected_arrival_date,
    )

    comparison = ScenarioComparison(
        baseline_order_quantity=baseline.order_calculation.final_order_quantity,
        committed_order_quantity=committed.order_calculation.final_order_quantity,
        conditional_order_quantity=conditional.order_calculation.final_order_quantity,
        approved_transfer_inbound=inbound_classification.approved_transfer_units_by_arrival,
        confirmed_supplier_inbound=inbound_classification.confirmed_supplier_units_by_arrival,
        pending_proposed_transfer_inbound=(
            inbound_classification.pending_proposed_units_by_arrival
        ),
    )

    return ThreeScenarioAnalysis(
        baseline=baseline,
        committed=committed,
        conditional=conditional,
        comparison=comparison,
    )
