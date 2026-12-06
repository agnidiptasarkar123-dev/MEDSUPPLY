from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.procurement import (
    InboundClassificationResult,
    OrderQuantityCalculation,
    PostArrivalExpiryRisk,
    ProcurementAction,
    ProcurementConfig,
    ScenarioComparison,
    classify_procurement_action,
)


def _dummy_inbound(
    *, pending_proposed: int = 0, late_committed: int = 0
) -> InboundClassificationResult:
    return InboundClassificationResult(
        confirmed_supplier_shipments=(),
        approved_transfer_shipments=(),
        proposed_transfer_shipments=(),
        ignored_inbound_ids=(),
        confirmed_supplier_units_by_arrival=0,
        approved_transfer_units_by_arrival=0,
        pending_proposed_units_by_arrival=pending_proposed,
        late_committed_units=late_committed,
        warnings=(),
    )


def _dummy_order(
    qty: int,
    *,
    partial: bool = False,
    expiry_risk: PostArrivalExpiryRisk = PostArrivalExpiryRisk.LOW,
) -> OrderQuantityCalculation:
    return OrderQuantityCalculation(
        raw_order_quantity=float(qty),
        rounded_after_multiple=qty,
        final_order_quantity=qty,
        uncovered_quantity=10.0 if partial else 0.0,
        partial_fulfilment=partial,
        moq_enforced=False,
        surplus_over_raw=0.0,
        post_arrival_expiry_risk=expiry_risk,
        warnings=(),
    )


def test_action_classification_follows_strict_precedence() -> None:
    cfg = ProcurementConfig(minimum_forecast_confidence=ConfidenceStatus.LOW)
    base_scen = ScenarioComparison(
        baseline_order_quantity=100,
        committed_order_quantity=100,
        conditional_order_quantity=100,
        approved_transfer_inbound=0,
        confirmed_supplier_inbound=0,
        pending_proposed_transfer_inbound=0,
    )

    # 1. DATA_REVIEW_REQUIRED overrides stockout/partial/order
    assert (
        classify_procurement_action(
            confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
            config=cfg,
            has_active_supplier=True,
            has_sufficient_horizon=True,
            stockout_before_arrival=True,
            order_calc=_dummy_order(100, partial=True),
            scenarios=base_scen,
            inventory_position=0,
            reorder_point=50.0,
            inbound_classification=_dummy_inbound(),
        )
        == ProcurementAction.DATA_REVIEW_REQUIRED
    )

    # 2. EMERGENCY_REVIEW_REQUIRED beats partial and review_transfers
    assert (
        classify_procurement_action(
            confidence_status=ConfidenceStatus.HIGH,
            config=cfg,
            has_active_supplier=True,
            has_sufficient_horizon=True,
            stockout_before_arrival=True,
            order_calc=_dummy_order(100, partial=True),
            scenarios=base_scen,
            inventory_position=0,
            reorder_point=50.0,
            inbound_classification=_dummy_inbound(),
        )
        == ProcurementAction.EMERGENCY_REVIEW_REQUIRED
    )

    # 3. PARTIAL_SUPPLY_AVAILABLE beats REVIEW_TRANSFERS_BEFORE_ORDER
    review_scen = ScenarioComparison(
        baseline_order_quantity=100,
        committed_order_quantity=100,
        conditional_order_quantity=20,
        approved_transfer_inbound=0,
        confirmed_supplier_inbound=0,
        pending_proposed_transfer_inbound=80,
    )
    assert (
        classify_procurement_action(
            confidence_status=ConfidenceStatus.HIGH,
            config=cfg,
            has_active_supplier=True,
            has_sufficient_horizon=True,
            stockout_before_arrival=False,
            order_calc=_dummy_order(100, partial=True),
            scenarios=review_scen,
            inventory_position=10,
            reorder_point=50.0,
            inbound_classification=_dummy_inbound(pending_proposed=80),
        )
        == ProcurementAction.PARTIAL_SUPPLY_AVAILABLE
    )

    # 4. REVIEW_TRANSFERS_BEFORE_ORDER beats ORDER_NOW
    assert (
        classify_procurement_action(
            confidence_status=ConfidenceStatus.HIGH,
            config=cfg,
            has_active_supplier=True,
            has_sufficient_horizon=True,
            stockout_before_arrival=False,
            order_calc=_dummy_order(100),
            scenarios=review_scen,
            inventory_position=10,
            reorder_point=50.0,
            inbound_classification=_dummy_inbound(pending_proposed=80),
        )
        == ProcurementAction.REVIEW_TRANSFERS_BEFORE_ORDER
    )

    # 5. ORDER_NOW
    assert (
        classify_procurement_action(
            confidence_status=ConfidenceStatus.HIGH,
            config=cfg,
            has_active_supplier=True,
            has_sufficient_horizon=True,
            stockout_before_arrival=False,
            order_calc=_dummy_order(100),
            scenarios=base_scen,
            inventory_position=10,
            reorder_point=50.0,
            inbound_classification=_dummy_inbound(),
        )
        == ProcurementAction.ORDER_NOW
    )

    # 6. MONITOR (late inbound or near ROP)
    zero_scen = ScenarioComparison(
        baseline_order_quantity=0,
        committed_order_quantity=0,
        conditional_order_quantity=0,
        approved_transfer_inbound=0,
        confirmed_supplier_inbound=0,
        pending_proposed_transfer_inbound=0,
    )
    assert (
        classify_procurement_action(
            confidence_status=ConfidenceStatus.HIGH,
            config=cfg,
            has_active_supplier=True,
            has_sufficient_horizon=True,
            stockout_before_arrival=False,
            order_calc=_dummy_order(0),
            scenarios=zero_scen,
            inventory_position=55,
            reorder_point=50.0,
            inbound_classification=_dummy_inbound(late_committed=40),
        )
        == ProcurementAction.MONITOR
    )

    # 7. NO_ORDER
    assert (
        classify_procurement_action(
            confidence_status=ConfidenceStatus.HIGH,
            config=cfg,
            has_active_supplier=True,
            has_sufficient_horizon=True,
            stockout_before_arrival=False,
            order_calc=_dummy_order(0),
            scenarios=zero_scen,
            inventory_position=300,
            reorder_point=50.0,
            inbound_classification=_dummy_inbound(),
        )
        == ProcurementAction.NO_ORDER
    )
