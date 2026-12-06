from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.procurement.domain import (
    InboundClassificationResult,
    OrderQuantityCalculation,
    PostArrivalExpiryRisk,
    ProcurementAction,
    ProcurementConfig,
    ScenarioComparison,
)

CONFIDENCE_RANK: dict[ConfidenceStatus, int] = {
    ConfidenceStatus.INSUFFICIENT_DATA: 0,
    ConfidenceStatus.LOW: 1,
    ConfidenceStatus.MEDIUM: 2,
    ConfidenceStatus.HIGH: 3,
}


def has_sufficient_forecast_confidence(
    confidence_status: ConfidenceStatus,
    minimum_required: ConfidenceStatus,
) -> bool:
    """Check whether forecast confidence meets the configured minimum rank."""
    return CONFIDENCE_RANK[confidence_status] >= CONFIDENCE_RANK[minimum_required]


def classify_procurement_action(
    *,
    confidence_status: ConfidenceStatus,
    config: ProcurementConfig,
    has_active_supplier: bool,
    has_sufficient_horizon: bool,
    stockout_before_arrival: bool,
    order_calc: OrderQuantityCalculation | None,
    scenarios: ScenarioComparison,
    inventory_position: int,
    reorder_point: float | None,
    inbound_classification: InboundClassificationResult,
) -> ProcurementAction:
    """Classify deterministic procurement action using strict safety precedence.

    Precedence:
    1. ``DATA_REVIEW_REQUIRED``
    2. ``EMERGENCY_REVIEW_REQUIRED``
    3. ``PARTIAL_SUPPLY_AVAILABLE``
    4. ``REVIEW_TRANSFERS_BEFORE_ORDER``
    5. ``ORDER_NOW``
    6. ``MONITOR``
    7. ``NO_ORDER``
    """
    if (
        not has_sufficient_forecast_confidence(
            confidence_status, config.minimum_forecast_confidence
        )
        or not has_active_supplier
        or not has_sufficient_horizon
        or order_calc is None
        or reorder_point is None
    ):
        return ProcurementAction.DATA_REVIEW_REQUIRED

    if config.emergency_escalation_enabled and stockout_before_arrival:
        return ProcurementAction.EMERGENCY_REVIEW_REQUIRED

    if order_calc.partial_fulfilment:
        return ProcurementAction.PARTIAL_SUPPLY_AVAILABLE

    committed_qty = scenarios.committed_order_quantity
    conditional_qty = scenarios.conditional_order_quantity
    if (
        committed_qty is not None
        and committed_qty > 0
        and conditional_qty is not None
        and (committed_qty - conditional_qty) >= config.transfer_review_reduction_threshold_units
    ):
        return ProcurementAction.REVIEW_TRANSFERS_BEFORE_ORDER

    if order_calc.final_order_quantity > 0:
        return ProcurementAction.ORDER_NOW

    watch_threshold = reorder_point * 1.2 + 1.0
    if (
        stockout_before_arrival
        or inbound_classification.pending_proposed_units_by_arrival > 0
        or inbound_classification.late_committed_units > 0
        or order_calc.post_arrival_expiry_risk
        in (PostArrivalExpiryRisk.MEDIUM, PostArrivalExpiryRisk.HIGH)
        or inventory_position <= watch_threshold
    ):
        return ProcurementAction.MONITOR

    return ProcurementAction.NO_ORDER
