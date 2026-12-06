from collections import defaultdict

from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
from app.engine.reporting.aggregation import ReportAggregationIndex
from app.engine.reporting.constants import EpistemicClassification
from app.engine.reporting.domain import (
    MedicinePerformanceReport,
    MedicinePerformanceRow,
    PaginationSpec,
    ReportFilter,
    ReportSnapshot,
)
from app.engine.reporting.filters import (
    facility_allowed,
    medicine_allowed,
    paginate_sequence,
    supplier_allowed,
)
from app.engine.reporting.validation import compute_canonical_sha256, resolve_medicine_hhi


def build_medicine_performance_report(
    snapshot: ReportSnapshot,
    index: ReportAggregationIndex,
    report_filter: ReportFilter,
    pagination: PaginationSpec | None = None,
) -> MedicinePerformanceReport:
    """Build Category 03 MedicinePerformanceReport strictly preserving unit & risk distribution."""
    as_of = snapshot.metadata.as_of_date
    p_start = report_filter.reporting_period_start or snapshot.metadata.reporting_period_start
    p_end = report_filter.reporting_period_end or snapshot.metadata.reporting_period_end
    report_id = compute_canonical_sha256(
        "RPT-MED",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    unresolved_by_med: dict[str, int] = defaultdict(int)
    for rs in snapshot.redistribution_summaries:
        for recv in rs.receiver_assessments:
            if recv.eligible and facility_allowed(recv.facility_id, report_filter):
                allocated = sum(
                    p.quantity
                    for p in index.dedup_proposals
                    if p.to_facility_id == recv.facility_id and p.medicine_id == recv.medicine_id
                )
                rem = max(0, recv.baseline_need_units - allocated)
                unresolved_by_med[recv.medicine_id] += rem

    rows: list[MedicinePerformanceRow] = []
    for med_id, med in index.medicine_by_id.items():
        if not medicine_allowed(med_id, report_filter):
            continue

        forecasts = [
            fc
            for fc in index.forecasts_by_medicine.get(med_id, ())
            if facility_allowed(fc.facility_id, report_filter)
            and (not report_filter.risk_tiers or fc.risk_tier in report_filter.risk_tiers)
            and (
                not report_filter.confidence_statuses
                or fc.confidence_status in report_filter.confidence_statuses
            )
        ]
        batches = [
            b
            for b in index.batches_by_medicine.get(med_id, ())
            if facility_allowed(b.facility_id, report_filter)
        ]

        storing_facs = {fc.facility_id for fc in forecasts if fc.usable_stock > 0} | {
            b.facility_id for b in batches if b.quantity > 0 and b.expiry_date >= as_of
        }
        demand_facs = {
            fc.facility_id
            for fc in forecasts
            if fc.forecast_daily_demand is not None and fc.forecast_daily_demand > 0.0
        }

        obs_units = 0.0
        has_obs_records = False
        for (fid, mid), cons in index.consumption_by_pair.items():
            if mid != med_id or not facility_allowed(fid, report_filter):
                continue
            for rec in cons.records:
                if p_start <= rec.date <= p_end:
                    obs_units += rec.units_used
                    has_obs_records = True

        hist_total = round(obs_units, 4) if has_obs_records else None
        hist_epistemic = (
            EpistemicClassification.OBSERVED if has_obs_records else EpistemicClassification.UNKNOWN
        )

        fc_demands = [
            fc.forecast_daily_demand for fc in forecasts if fc.forecast_daily_demand is not None
        ]
        fc_daily_total = round(sum(fc_demands), 4) if fc_demands else None

        conf_dist: dict[ConfidenceStatus, int] = {c: 0 for c in ConfidenceStatus}
        risk_dist: dict[RiskTier, int] = {r: 0 for r in RiskTier}
        doc_by_fac: dict[str, float | None] = {}
        for fc in forecasts:
            conf_dist[fc.confidence_status] += 1
            risk_dist[fc.risk_tier] += 1
            doc_by_fac[fc.facility_id] = fc.days_of_cover

        usable_batch_inv = sum(b.quantity for b in batches if b.expiry_date >= as_of)
        expired_batch_inv = sum(b.quantity for b in batches if b.expiry_date < as_of)
        at_risk_batches = 0
        proj_wastage_vals: list[float] = []
        for fid in sorted({fc.facility_id for fc in forecasts} | {b.facility_id for b in batches}):
            exp_sum = index.expiry_summaries_by_pair.get((fid, med_id))
            if exp_sum is not None:
                at_risk_batches += exp_sum.at_risk_batch_count
                if exp_sum.total_projected_wastage is not None:
                    proj_wastage_vals.append(exp_sum.total_projected_wastage)
        proj_wastage_total = round(sum(proj_wastage_vals), 4) if proj_wastage_vals else None

        props = [
            p
            for p in index.proposals_by_medicine.get(med_id, ())
            if facility_allowed(p.from_facility_id, report_filter)
            or facility_allowed(p.to_facility_id, report_filter)
        ]
        suggs = [
            s
            for s in index.suggestions_by_medicine.get(med_id, ())
            if facility_allowed(s.facility_id, report_filter)
            and supplier_allowed(s.supplier_id, report_filter)
        ]
        committed_u = sum(
            s.scenarios.committed_order_quantity
            for s in suggs
            if s.scenarios.committed_order_quantity is not None
        )
        conditional_u = sum(
            s.scenarios.conditional_order_quantity
            for s in suggs
            if s.scenarios.conditional_order_quantity is not None
        )

        med_suppliers = [
            sup
            for sup in index.suppliers_by_medicine.get(med_id, ())
            if supplier_allowed(sup.supplier_id, report_filter)
        ]
        lead_times = {sup.supplier_id: sup.lead_time_days for sup in med_suppliers}
        share_recs = index.shares_by_medicine.get(med_id, ())
        net_hhi = (
            snapshot.network_report.supplier_dependency_summary.hhi_by_medicine
            if snapshot.network_report is not None
            else {}
        )
        hhi_val = resolve_medicine_hhi(share_recs, net_hhi, med_id)

        rows.append(
            MedicinePerformanceRow(
                medicine_id=med_id,
                medicine_name=med.medicine_name,
                unit=med.unit,
                criticality=med.criticality,
                facilities_storing_count=len(storing_facs),
                facilities_with_demand_count=len(demand_facs),
                historical_consumption_total=hist_total,
                historical_consumption_epistemic=hist_epistemic,
                forecast_daily_demand_total=fc_daily_total,
                forecast_confidence_distribution=conf_dist,
                days_of_cover_by_facility=dict(sorted(doc_by_fac.items())),
                stockout_risk_distribution=risk_dist,
                total_usable_batch_inventory=usable_batch_inv,
                total_expired_batch_inventory=expired_batch_inv,
                at_risk_expiry_batch_count=at_risk_batches,
                projected_wastage_units=proj_wastage_total,
                redistribution_proposal_count=len(props),
                proposed_transfer_units=sum(p.quantity for p in props),
                procurement_suggestion_count=len(suggs),
                committed_procurement_units=committed_u,
                conditional_procurement_units=conditional_u,
                supplier_count=len(med_suppliers),
                supplier_lead_times_days=dict(sorted(lead_times.items())),
                dependency_hhi=round(hhi_val, 6) if hhi_val is not None else None,
                unresolved_facility_needs_units=unresolved_by_med[med_id],
            )
        )

    sorted_rows = tuple(sorted(rows, key=lambda r: r.medicine_id))
    paged_rows, page_meta = paginate_sequence(sorted_rows, pagination)
    return MedicinePerformanceReport(
        report_id=report_id,
        as_of_date=as_of,
        rows=paged_rows,
        pagination=page_meta,
    )
