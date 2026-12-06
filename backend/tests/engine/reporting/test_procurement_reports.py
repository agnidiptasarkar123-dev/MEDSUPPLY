from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.procurement.domain import ProcurementAction
from app.engine.reporting import (
    MonetaryAvailabilityStatus,
    ReportFilter,
    generate_operational_report,
)

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_procurement_report_separates_scenarios_and_omits_fabricated_costs() -> None:
    snap = make_full_reporting_snapshot()
    rep = generate_operational_report(snap)
    pr = rep.procurement_report
    assert len(pr.rows) >= 1
    assert pr.monetary_valuation_status == MonetaryAvailabilityStatus.UNAVAILABLE_NO_COST_DATA
    assert "UNAVAILABLE_NO_COST_DATA" in pr.monetary_disclosure
    row = pr.rows[0]
    src = snap.procurement_summaries[0].suggestions[0]
    assert row.baseline_order_quantity == src.scenarios.baseline_order_quantity
    assert row.committed_order_quantity == src.scenarios.committed_order_quantity
    assert row.conditional_order_quantity == src.scenarios.conditional_order_quantity
    assert row.supplier_moq == src.minimum_order_quantity
    assert row.monetary_valuation_status == MonetaryAvailabilityStatus.UNAVAILABLE_NO_COST_DATA

    # Recommendation type, confidence, and workflow status filter paths
    empty_conf = generate_operational_report(
        snap,
        report_filter=ReportFilter(confidence_statuses=(ConfidenceStatus.LOW,)),
    )
    assert empty_conf.procurement_report.rows == ()

    empty_wf = generate_operational_report(
        snap,
        report_filter=ReportFilter(workflow_statuses=("COMPLETED",)),
    )
    assert empty_wf.procurement_report.rows == ()

    matching_act = generate_operational_report(
        snap,
        report_filter=ReportFilter(recommendation_types=(src.procurement_action.value,)),
    )
    assert len(matching_act.procurement_report.rows) == 1
    non_matching_act = generate_operational_report(
        snap,
        report_filter=ReportFilter(
            recommendation_types=(
                ProcurementAction.NO_ORDER.value
                if src.procurement_action != ProcurementAction.NO_ORDER
                else ProcurementAction.ORDER_NOW.value,
            ),
        ),
    )
    assert non_matching_act.procurement_report.rows == ()
