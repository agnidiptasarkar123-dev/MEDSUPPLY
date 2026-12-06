from collections import defaultdict

from app.engine.reporting.aggregation import ReportAggregationIndex
from app.engine.reporting.domain import (
    PaginationSpec,
    ReportFilter,
    ReportSnapshot,
    SupplierPerformanceReport,
    SupplierPerformanceRow,
)
from app.engine.reporting.filters import medicine_allowed, paginate_sequence, supplier_allowed
from app.engine.reporting.validation import (
    compute_canonical_sha256,
    resolve_medicine_hhi,
    safe_divide,
)


def build_supplier_performance_report(
    snapshot: ReportSnapshot,
    index: ReportAggregationIndex,
    report_filter: ReportFilter,
    pagination: PaginationSpec | None = None,
) -> SupplierPerformanceReport:
    """Build Category 07 SupplierPerformanceReport preserving lead-time epistemic classes."""
    as_of = snapshot.metadata.as_of_date
    report_id = compute_canonical_sha256(
        "RPT-SUP",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    dt_delayed_deliveries = sum(
        r.scenario_metrics.delayed_delivery_count for r in snapshot.digital_twin_results
    )
    single_sup_meds = {
        mid
        for mid, sups in index.suppliers_by_medicine.items()
        if medicine_allowed(mid, report_filter) and len(sups) == 1
    }

    rows: list[SupplierPerformanceRow] = []
    missing_hist_count = 0
    for sup_id in sorted(index.suppliers_by_id):
        if not supplier_allowed(sup_id, report_filter):
            continue
        sup_opts = [
            o
            for o in index.suppliers_by_id[sup_id]
            if medicine_allowed(o.medicine_id, report_filter)
        ]
        if not sup_opts:
            continue

        sup_name = sup_opts[0].supplier_name
        meds_supplied = tuple(sorted({o.medicine_id for o in sup_opts}))
        contractual_lts = {o.medicine_id: o.lead_time_days for o in sup_opts}
        proj_lts = {
            s.medicine_id: s.lead_time_days
            for s in index.procurement_suggestions
            if s.supplier_id == sup_id
            and s.lead_time_days is not None
            and medicine_allowed(s.medicine_id, report_filter)
        }

        deliveries = [
            d
            for d in index.deliveries_by_supplier.get(sup_id, ())
            if medicine_allowed(d.medicine_id, report_filter)
        ]
        rec_count = len(deliveries)
        delays = [d for d in deliveries if d.delay_days > 0]
        delay_count = len(delays)
        status_dist: dict[str, int] = defaultdict(int)
        for d in deliveries:
            status_dist["DELAYED" if d.delay_days > 0 else "ON_TIME"] += 1

        avg_delay = (
            round(v, 4)
            if (v := safe_divide(float(sum(d.delay_days for d in deliveries)), float(rec_count)))
            is not None
            else None
        )

        net_hhi = (
            snapshot.network_report.supplier_dependency_summary.hhi_by_medicine
            if snapshot.network_report is not None
            else {}
        )
        hhi_map: dict[str, float | None] = {}
        for mid in meds_supplied:
            hhi_val = resolve_medicine_hhi(index.shares_by_medicine.get(mid, ()), net_hhi, mid)
            hhi_map[mid] = round(hhi_val, 6) if hhi_val is not None else None

        warnings: list[str] = []
        missing_hist = rec_count == 0
        if missing_hist:
            missing_hist_count += 1
            reliability = "INSUFFICIENT_DELIVERY_HISTORY"
            avg_note = "No historical SupplierDeliveryObservation records supplied."
            warnings.append(f"Supplier {sup_id!r} lacks recorded historical delivery observations.")
        else:
            avg_note = (
                f"Mean observed delay={avg_delay:.2f}d over {rec_count} recorded deliveries; "
                f"contractual baseline tracked separately."
                if avg_delay is not None
                else ""
            )
            if delay_count == 1:
                reliability = "SINGLE_DELAY_OBSERVED_NOT_UNRELIABLE"
                warnings.append(
                    "Single delayed delivery observed; insufficient evidence to classify "
                    "supplier unreliable."
                )
            elif rec_count >= 3 and delay_count >= 2:
                reliability = "RECURRING_DELAY_PATTERN_OBSERVED"
            else:
                reliability = "NO_RECURRING_DELAY_PATTERN"

        sup_single_meds = tuple(sorted(m for m in meds_supplied if m in single_sup_meds))
        rows.append(
            SupplierPerformanceRow(
                supplier_id=sup_id,
                supplier_name=sup_name,
                medicines_supplied=meds_supplied,
                contractual_lead_time_by_medicine=dict(sorted(contractual_lts.items())),
                recorded_delivery_count=rec_count,
                recorded_delay_count=delay_count,
                average_recorded_actual_lead_time_note=avg_note,
                recorded_average_delay_days=avg_delay,
                delivery_status_distribution=dict(sorted(status_dist.items())),
                projected_lead_time_by_medicine=dict(sorted(proj_lts.items())),
                hypothetical_digital_twin_delay_days=dt_delayed_deliveries,
                hhi_by_medicine=dict(sorted(hhi_map.items())),
                single_supplier_dependency_medicines=sup_single_meds,
                missing_delivery_history=missing_hist,
                reliability_assessment=reliability,
                supplier_data_quality_warnings=tuple(warnings),
            )
        )

    sorted_rows = tuple(sorted(rows, key=lambda r: r.supplier_id))
    paged_rows, page_meta = paginate_sequence(sorted_rows, pagination)
    return SupplierPerformanceReport(
        report_id=report_id,
        as_of_date=as_of,
        suppliers_represented=len(sorted_rows),
        single_supplier_medicines_count=len(single_sup_meds),
        suppliers_missing_delivery_history_count=missing_hist_count,
        rows=paged_rows,
        pagination=page_meta,
    )
