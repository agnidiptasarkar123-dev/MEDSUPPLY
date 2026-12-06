from collections import defaultdict

from app.engine.procurement.domain import ProcurementAction
from app.engine.reporting.aggregation import ReportAggregationIndex
from app.engine.reporting.constants import MonetaryAvailabilityStatus
from app.engine.reporting.domain import (
    PaginationSpec,
    ProcurementPerformanceReport,
    ProcurementPerformanceRow,
    ReportFilter,
    ReportSnapshot,
)
from app.engine.reporting.filters import (
    facility_allowed,
    medicine_allowed,
    paginate_sequence,
    supplier_allowed,
)
from app.engine.reporting.validation import compute_canonical_sha256


def build_procurement_performance_report(
    snapshot: ReportSnapshot,
    index: ReportAggregationIndex,
    report_filter: ReportFilter,
    pagination: PaginationSpec | None = None,
) -> ProcurementPerformanceReport:
    """Build Category 06 ProcurementPerformanceReport keeping Scenarios A/B/C strictly apart."""
    as_of = snapshot.metadata.as_of_date
    report_id = compute_canonical_sha256(
        "RPT-PROC",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    baseline_by_unit: dict[str, int] = defaultdict(int)
    committed_by_unit: dict[str, int] = defaultdict(int)
    conditional_by_unit: dict[str, int] = defaultdict(int)
    emergency_count = 0

    rows: list[ProcurementPerformanceRow] = []
    for sugg in index.procurement_suggestions:
        if (
            not facility_allowed(sugg.facility_id, report_filter)
            or not medicine_allowed(sugg.medicine_id, report_filter)
            or not supplier_allowed(sugg.supplier_id, report_filter)
        ):
            continue
        if (
            report_filter.recommendation_types
            and sugg.procurement_action.value not in report_filter.recommendation_types
        ):
            continue
        if (
            report_filter.confidence_statuses
            and sugg.confidence_status not in report_filter.confidence_statuses
        ):
            continue

        wf = index.workflows_by_source_rec.get(sugg.suggestion_id)
        wf_status = wf.current_status if wf is not None else "UNREGISTERED_ADVISORY"
        if report_filter.workflow_statuses and wf_status not in report_filter.workflow_statuses:
            continue

        unit = index.unit_by_medicine[sugg.medicine_id]
        fc = index.forecasts_by_pair.get((sugg.facility_id, sugg.medicine_id))
        daily_demand = fc.forecast_daily_demand if fc is not None else None

        sc = sugg.scenarios
        if sc.baseline_order_quantity is not None:
            baseline_by_unit[unit] += sc.baseline_order_quantity
        if sc.committed_order_quantity is not None:
            committed_by_unit[unit] += sc.committed_order_quantity
        if sc.conditional_order_quantity is not None:
            conditional_by_unit[unit] += sc.conditional_order_quantity
        is_emergency = sugg.procurement_action == ProcurementAction.EMERGENCY_REVIEW_REQUIRED
        if is_emergency:
            emergency_count += 1

        rows.append(
            ProcurementPerformanceRow(
                suggestion_id=sugg.suggestion_id,
                facility_id=sugg.facility_id,
                medicine_id=sugg.medicine_id,
                unit=unit,
                supplier_id=sugg.supplier_id,
                supplier_lead_time_days=sugg.lead_time_days,
                daily_demand=daily_demand,
                lead_time_demand=sugg.lead_time_demand,
                safety_stock=sugg.safety_stock,
                reorder_point=sugg.reorder_point,
                inventory_position=sugg.inventory_position,
                confirmed_inbound=sugg.reasoning_trace.inbound.confirmed_inbound,
                approved_transfer_inbound=sugg.reasoning_trace.inbound.approved_transfer_inbound,
                proposed_transfer_inbound=sugg.reasoning_trace.inbound.proposed_transfer_inbound,
                baseline_order_quantity=sc.baseline_order_quantity,
                committed_order_quantity=sc.committed_order_quantity,
                conditional_order_quantity=sc.conditional_order_quantity,
                supplier_moq=sugg.minimum_order_quantity,
                order_multiple=sugg.order_multiple,
                maximum_order_quantity=sugg.maximum_order_quantity,
                procurement_action=sugg.procurement_action,
                emergency_review_status=is_emergency,
                expected_delivery_date=sugg.expected_arrival_date,
                post_arrival_expiry_risk=sugg.post_arrival_expiry_risk,
                procurement_approval_status=wf_status,
                monetary_valuation_status=MonetaryAvailabilityStatus.UNAVAILABLE_NO_COST_DATA,
            )
        )

    sorted_rows = tuple(sorted(rows, key=lambda r: (r.facility_id, r.medicine_id, r.suggestion_id)))
    paged_rows, page_meta = paginate_sequence(sorted_rows, pagination)
    return ProcurementPerformanceReport(
        report_id=report_id,
        as_of_date=as_of,
        baseline_order_total_by_unit=dict(sorted(baseline_by_unit.items())),
        committed_order_total_by_unit=dict(sorted(committed_by_unit.items())),
        conditional_order_total_by_unit=dict(sorted(conditional_by_unit.items())),
        emergency_review_count=emergency_count,
        rows=paged_rows,
        pagination=page_meta,
    )
