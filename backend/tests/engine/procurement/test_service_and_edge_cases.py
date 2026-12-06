import datetime

from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.procurement import (
    InboundSourceType,
    InboundStatus,
    ProcurementAction,
    ProcurementConfig,
    ProcurementNetworkInput,
    plan_facility_medicine_procurement,
    plan_network_procurement,
)
from app.engine.redistribution.domain import SafetyStockOverride

from tests.engine.procurement.helpers import (
    make_batch,
    make_procurement_input,
    make_shipment,
    make_supplier,
    make_transfer_proposal,
)


def test_no_active_supplier_and_short_forecast_horizon_data_review() -> None:
    as_of = datetime.date(2026, 4, 1)

    no_sup = make_procurement_input(as_of_date=as_of, suppliers=())
    res_no_sup = plan_facility_medicine_procurement(no_sup)
    assert res_no_sup.procurement_action == ProcurementAction.DATA_REVIEW_REQUIRED
    assert res_no_sup.final_order_quantity is None
    assert res_no_sup.scenarios.committed_order_quantity is None

    short_horizon = make_procurement_input(
        as_of_date=as_of,
        daily_demands=[10.0] * 6,
        suppliers=(make_supplier(lead_time_days=5),),
    )
    res_short = plan_facility_medicine_procurement(short_horizon)
    assert res_short.procurement_action == ProcurementAction.DATA_REVIEW_REQUIRED
    assert res_short.target_cover_demand is None
    assert res_short.final_order_quantity is None


def test_edge_cases_expired_only_zero_demand_low_confidence_and_stale_usable_mismatch() -> None:
    as_of = datetime.date(2026, 4, 1)

    # 1. Expired-only stock -> usable=0 -> emergency pre-arrival shortage
    expired_only = make_procurement_input(
        as_of_date=as_of,
        batches=(
            make_batch(
                batch_id="EXP-1",
                quantity=200,
                expiry_date=as_of - datetime.timedelta(days=1),
            ),
        ),
        daily_demands=[10.0] * 35,
    )
    res_exp = plan_facility_medicine_procurement(expired_only)
    assert res_exp.usable_stock == 0
    assert res_exp.stockout_before_arrival is True
    assert res_exp.procurement_action == ProcurementAction.EMERGENCY_REVIEW_REQUIRED
    assert res_exp.suggested_order_date == as_of

    # 2. Zero forecast demand -> raw order = 0 -> NO_ORDER (even when usable is small > ROP)
    zero_demand = make_procurement_input(
        as_of_date=as_of,
        batches=(
            make_batch(batch_id="B1", quantity=50, expiry_date=as_of + datetime.timedelta(90)),
        ),
        daily_demands=[0.0] * 35,
        history_values=[0.0] * 30,
    )
    res_zero = plan_facility_medicine_procurement(zero_demand)
    assert res_zero.final_order_quantity == 0
    assert res_zero.procurement_action == ProcurementAction.NO_ORDER
    assert res_zero.suggested_order_date is None

    # 3. Low forecast confidence passes default minimum LOW with warning, fails MEDIUM threshold
    low_conf_item = make_procurement_input(
        as_of_date=as_of,
        confidence=ConfidenceStatus.LOW,
        batches=(
            make_batch(batch_id="B1", quantity=600, expiry_date=as_of + datetime.timedelta(90)),
        ),
    )
    res_low_ok = plan_facility_medicine_procurement(low_conf_item)
    assert res_low_ok.procurement_action == ProcurementAction.NO_ORDER
    assert any("LOW" in w for w in res_low_ok.reasoning_trace.data_quality_warnings)

    strict_conf_item = make_procurement_input(
        as_of_date=as_of,
        confidence=ConfidenceStatus.LOW,
        config=ProcurementConfig(minimum_forecast_confidence=ConfidenceStatus.MEDIUM),
    )
    assert (
        plan_facility_medicine_procurement(strict_conf_item).procurement_action
        == ProcurementAction.DATA_REVIEW_REQUIRED
    )

    # 4. Insufficient history (< 28 obs) without override triggers DATA_REVIEW_REQUIRED
    short_hist_item = make_procurement_input(
        as_of_date=as_of,
        history_values=[10.0] * 10,
    )
    res_short_hist = plan_facility_medicine_procurement(short_hist_item)
    assert res_short_hist.procurement_action == ProcurementAction.DATA_REVIEW_REQUIRED
    assert res_short_hist.safety_stock is None

    # 5. SafetyStockOverride unblocks insufficient history
    override_item = make_procurement_input(
        as_of_date=as_of,
        history_values=[10.0] * 10,
        safety_stock_override=SafetyStockOverride(
            facility_id="FAC-1", medicine_id="MED-1", safety_stock_units=12
        ),
        batches=(
            make_batch(batch_id="B1", quantity=400, expiry_date=as_of + datetime.timedelta(90)),
        ),
    )
    res_ovr = plan_facility_medicine_procurement(override_item)
    assert res_ovr.safety_stock == 12
    assert res_ovr.procurement_action == ProcurementAction.NO_ORDER


def test_stale_forecast_usable_stock_warning_and_stockout_without_predicted_date() -> None:
    as_of = datetime.date(2026, 4, 1)
    # Force usable_stock mismatch between batches (20) and forecast.usable_stock (120)
    # plus predicted_stockout_date=None while order is triggered
    mismatch_item = make_procurement_input(
        as_of_date=as_of,
        batches=(
            make_batch(batch_id="B1", quantity=20, expiry_date=as_of + datetime.timedelta(days=90)),
        ),
    )
    mismatched_forecast = mismatch_item.forecast.model_copy(
        update={"usable_stock": 120, "predicted_stockout_date": None}
    )
    patched = mismatch_item.model_copy(update={"forecast": mismatched_forecast})
    res = plan_facility_medicine_procurement(patched)
    assert res.usable_stock == 20
    assert res.latest_feasible_order_date == as_of
    assert any(
        "differs from forecast.usable_stock" in w for w in res.reasoning_trace.data_quality_warnings
    )


def test_network_procurement_permutation_invariance_and_totals() -> None:
    as_of = datetime.date(2026, 4, 1)
    i1 = make_procurement_input(
        facility_id="FAC-B",
        medicine_id="MED-2",
        as_of_date=as_of,
        batches=(
            make_batch(batch_id="B1", facility_id="FAC-B", medicine_id="MED-2", quantity=500),
        ),
    )
    i2 = make_procurement_input(
        facility_id="FAC-A",
        medicine_id="MED-1",
        as_of_date=as_of,
        batches=(make_batch(batch_id="B1", facility_id="FAC-A", medicine_id="MED-1", quantity=70),),
        transfer_proposals=(
            make_transfer_proposal(
                proposal_id="P-1",
                as_of_date=as_of,
                to_facility_id="FAC-A",
                medicine_id="MED-1",
                quantity=50,
            ),
        ),
    )
    i3 = make_procurement_input(
        facility_id="FAC-C",
        medicine_id="MED-1",
        as_of_date=as_of,
        batches=(make_batch(batch_id="B1", facility_id="FAC-C", medicine_id="MED-1", quantity=10),),
        inbound_shipments=(
            make_shipment(
                inbound_id="SUP-1",
                facility_id="FAC-C",
                medicine_id="MED-1",
                quantity=150,
                expected_arrival_date=as_of + datetime.timedelta(days=2),
                status=InboundStatus.CONFIRMED,
                source_type=InboundSourceType.SUPPLIER_PO,
            ),
        ),
    )

    sum1 = plan_network_procurement(ProcurementNetworkInput(as_of_date=as_of, items=(i1, i2, i3)))
    sum2 = plan_network_procurement(ProcurementNetworkInput(as_of_date=as_of, items=(i3, i1, i2)))

    assert sum1 == sum2
    assert sum1.facilities_analysed == 3
    assert sum1.medicines_analysed == 2
    assert [(s.facility_id, s.medicine_id) for s in sum1.suggestions] == [
        ("FAC-A", "MED-1"),
        ("FAC-B", "MED-2"),
        ("FAC-C", "MED-1"),
    ]
    assert sum1.total_committed_order_units == sum(
        s.final_order_quantity or 0 for s in sum1.suggestions
    )
    assert sum1.total_conditional_order_units == sum(
        s.scenarios.conditional_order_quantity or 0 for s in sum1.suggestions
    )
