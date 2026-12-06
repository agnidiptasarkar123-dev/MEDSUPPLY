import datetime

from app.engine.procurement import (
    ProcurementAction,
    build_deterministic_suggestion_id,
    plan_facility_medicine_procurement,
)

from tests.engine.procurement.helpers import make_procurement_input


def test_deterministic_suggestion_id_and_trace_numerical_parity() -> None:
    as_of = datetime.date(2026, 4, 1)
    id1 = build_deterministic_suggestion_id(
        as_of_date=as_of,
        facility_id="FAC-1",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        action=ProcurementAction.ORDER_NOW,
        final_order_quantity=120,
    )
    id2 = build_deterministic_suggestion_id(
        as_of_date=as_of,
        facility_id="FAC-1",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        action=ProcurementAction.ORDER_NOW,
        final_order_quantity=120,
    )
    id3 = build_deterministic_suggestion_id(
        as_of_date=as_of,
        facility_id="FAC-1",
        medicine_id="MED-1",
        supplier_id=None,
        action=ProcurementAction.DATA_REVIEW_REQUIRED,
        final_order_quantity=None,
    )
    assert id1 == id2
    assert id1.startswith("PROC-")
    assert id1 != id3

    item = make_procurement_input(as_of_date=as_of)
    suggestion = plan_facility_medicine_procurement(item)
    trace = suggestion.reasoning_trace

    assert trace.facility_id == suggestion.facility_id
    assert trace.medicine_id == suggestion.medicine_id
    assert trace.supplier_id == suggestion.supplier_id
    assert trace.inputs.usable_stock == suggestion.usable_stock
    assert trace.inputs.supplier_lead_time_days == suggestion.lead_time_days
    assert trace.calculations.lead_time_demand == suggestion.lead_time_demand
    assert trace.calculations.safety_stock == suggestion.safety_stock
    assert trace.calculations.reorder_point == suggestion.reorder_point
    assert trace.calculations.target_cover_demand == suggestion.target_cover_demand
    assert trace.calculations.projected_stock_at_arrival == suggestion.projected_stock_at_receipt
    assert trace.calculations.raw_order_quantity == suggestion.raw_order_quantity
    assert trace.calculations.final_order_quantity == suggestion.final_order_quantity
    assert trace.scenarios == suggestion.scenarios
    assert trace.decision == suggestion.procurement_action
    assert str(suggestion.final_order_quantity) in trace.order_rounding_explanation
    assert f"{suggestion.safety_stock}" in trace.safety_stock_explanation
