from collections import defaultdict

from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
from app.engine.redistribution.domain import RedistributionFacility
from app.engine.reporting.aggregation import ReportAggregationIndex
from app.engine.reporting.domain import (
    FacilityComparisonIndex,
    FacilityPerformanceReport,
    FacilityPerformanceRow,
    PaginationSpec,
    ReportConfig,
    ReportFilter,
    ReportSnapshot,
)
from app.engine.reporting.filters import facility_allowed, medicine_allowed, paginate_sequence
from app.engine.reporting.validation import compute_canonical_sha256, safe_divide


def _build_optional_comparison_index(
    *,
    usable_units_present: int,
    tracked_count: int,
    critical_or_high_count: int,
    at_risk_batches: int,
    total_batches: int,
    avg_coverage: float | None,
    insufficient: bool,
    weights: tuple[float, float, float],
) -> FacilityComparisonIndex:
    """Compute a strictly documented, normalised comparison index without unit mixing."""
    formula = (
        "I = w0 * (1 - critical_or_high_ratio) + w1 * (1 - at_risk_batch_ratio) "
        "+ w2 * mean_observation_coverage"
    )
    if insufficient or tracked_count == 0 or avg_coverage is None or usable_units_present == 0:
        return FacilityComparisonIndex(
            comparable=False,
            index_value=None,
            formula=formula,
            component_values={
                "non_critical_high_ratio": None,
                "healthy_batch_ratio": None,
                "mean_observation_coverage": avg_coverage,
            },
            weights_used=weights,
            evidence_limitation_note=(
                "Insufficient observations or missing forecasts; facility index omitted."
            ),
        )
    c1 = max(0.0, 1.0 - (critical_or_high_count / tracked_count))
    c2 = 1.0 if total_batches == 0 else max(0.0, 1.0 - (at_risk_batches / total_batches))
    c3 = max(0.0, min(1.0, avg_coverage))
    idx_val = round(weights[0] * c1 + weights[1] * c2 + weights[2] * c3, 6)
    return FacilityComparisonIndex(
        comparable=True,
        index_value=idx_val,
        formula=formula,
        component_values={
            "non_critical_high_ratio": round(c1, 6),
            "healthy_batch_ratio": round(c2, 6),
            "mean_observation_coverage": round(c3, 6),
        },
        weights_used=weights,
        evidence_limitation_note=(
            "Normalised unit-free ratios only; does not combine incompatible medicine quantities."
        ),
    )


def build_facility_performance_report(
    snapshot: ReportSnapshot,
    index: ReportAggregationIndex,
    report_filter: ReportFilter,
    config: ReportConfig,
    pagination: PaginationSpec | None = None,
) -> FacilityPerformanceReport:
    """Build Category 02 FacilityPerformanceReport preserving per-unit totals cleanly."""
    as_of = snapshot.metadata.as_of_date
    report_id = compute_canonical_sha256(
        "RPT-FAC",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    unresolved_by_fac_med: dict[tuple[str, str], int] = defaultdict(int)
    for rs in snapshot.redistribution_summaries:
        for recv in rs.receiver_assessments:
            if recv.eligible:
                allocated = sum(
                    p.quantity
                    for p in index.dedup_proposals
                    if p.to_facility_id == recv.facility_id and p.medicine_id == recv.medicine_id
                )
                rem = max(0, recv.baseline_need_units - allocated)
                if rem > 0:
                    unresolved_by_fac_med[(recv.facility_id, recv.medicine_id)] += rem

    m08_findings_by_fac: dict[str, int] = defaultdict(int)
    if snapshot.network_report is not None:
        for finding in snapshot.network_report.findings:
            for fid in finding.affected_facility_ids:
                m08_findings_by_fac[fid] += 1

    rows: list[FacilityPerformanceRow] = []
    insufficient_facilities = 0

    for fac_id, fac in index.facility_by_id.items():
        if not facility_allowed(fac_id, report_filter):
            continue

        fac_type = fac.facility_type if isinstance(fac, RedistributionFacility) else "facility"
        forecasts = [
            fc
            for fc in index.forecasts_by_facility.get(fac_id, ())
            if medicine_allowed(fc.medicine_id, report_filter)
            and (not report_filter.risk_tiers or fc.risk_tier in report_filter.risk_tiers)
            and (
                not report_filter.confidence_statuses
                or fc.confidence_status in report_filter.confidence_statuses
            )
        ]
        batches = [
            b
            for b in index.batches_by_facility.get(fac_id, ())
            if medicine_allowed(b.medicine_id, report_filter)
        ]

        tracked_meds = {fc.medicine_id for fc in forecasts} | {b.medicine_id for b in batches}
        usable_by_unit: dict[str, int] = defaultdict(int)
        expired_by_unit: dict[str, int] = defaultdict(int)
        if forecasts:
            for fc in forecasts:
                usable_by_unit[fc.unit] += fc.usable_stock
                expired_by_unit[fc.unit] += fc.expired_stock
        else:
            for b in batches:
                unit = index.unit_by_medicine[b.medicine_id]
                if b.expiry_date < as_of:
                    expired_by_unit[unit] += b.quantity
                else:
                    usable_by_unit[unit] += b.quantity

        risk_dist: dict[RiskTier, int] = {tier: 0 for tier in RiskTier}
        doc_units: set[str] = set()
        doc_values: list[float] = []
        cov_values: list[float] = []
        warnings: set[str] = set()
        insufficient = len(forecasts) == 0

        for fc in forecasts:
            risk_dist[fc.risk_tier] += 1
            cov_values.append(fc.observation_coverage)
            warnings.update(fc.data_quality_warnings)
            if fc.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA:
                insufficient = True
            if fc.days_of_cover is not None:
                doc_values.append(fc.days_of_cover)
                doc_units.add(fc.unit)

        if len(doc_units) == 1 and doc_values:
            avg_doc: float | None = round(sum(doc_values) / len(doc_values), 4)
            unit_lbl = next(iter(doc_units))
            avg_doc_note = f"Computed across {len(doc_values)} pairs in unit {unit_lbl!r}."
        elif len(doc_units) > 1:
            avg_doc = None
            avg_doc_note = "Omitted because tracked medicines do not share a single unit basis."
        else:
            avg_doc = None
            avg_doc_note = "Omitted due to zero valid days-of-cover forecasts."

        proj_wastage_by_unit: dict[str, float] = defaultdict(float)
        at_risk_batch_count = 0
        total_batch_count = 0
        for mid in sorted(tracked_meds):
            exp_sum = index.expiry_summaries_by_pair.get((fac_id, mid))
            if exp_sum is not None:
                at_risk_batch_count += exp_sum.at_risk_batch_count
                total_batch_count += len(exp_sum.batch_results)
                if exp_sum.total_projected_wastage is not None:
                    proj_wastage_by_unit[exp_sum.unit] = round(
                        proj_wastage_by_unit[exp_sum.unit] + exp_sum.total_projected_wastage,
                        4,
                    )
                warnings.update(exp_sum.data_quality_warnings)

        prop_out = [
            p
            for p in index.proposals_by_from_facility.get(fac_id, ())
            if medicine_allowed(p.medicine_id, report_filter)
        ]
        prop_in = [
            p
            for p in index.proposals_by_to_facility.get(fac_id, ())
            if medicine_allowed(p.medicine_id, report_filter)
        ]
        wfs = [
            w
            for w in index.workflows_by_facility.get(fac_id, ())
            if medicine_allowed(w.medicine_id, report_filter)
        ]
        app_out = sum(
            1
            for w in wfs
            if w.recommendation_type == "TRANSFER"
            and w.facility_id == fac_id
            and w.current_status in {"APPROVED", "IN_TRANSIT", "COMPLETED"}
        )
        app_in = sum(
            1
            for w in wfs
            if w.recommendation_type == "TRANSFER"
            and w.to_facility_id == fac_id
            and w.current_status in {"APPROVED", "IN_TRANSIT", "COMPLETED"}
        )
        completed_trf = sum(
            1
            for w in wfs
            if w.recommendation_type == "TRANSFER" and w.current_status == "COMPLETED"
        )

        unresolved_by_unit: dict[str, int] = defaultdict(int)
        for (fid, mid), rem_qty in unresolved_by_fac_med.items():
            if fid == fac_id and medicine_allowed(mid, report_filter):
                unresolved_by_unit[index.unit_by_medicine[mid]] += rem_qty

        suggs = [
            s
            for s in index.suggestions_by_facility.get(fac_id, ())
            if medicine_allowed(s.medicine_id, report_filter)
        ]
        committed_proc_by_unit: dict[str, int] = defaultdict(int)
        for sugg in suggs:
            unit = index.unit_by_medicine[sugg.medicine_id]
            c_qty = sugg.scenarios.committed_order_quantity
            if c_qty is not None and c_qty > 0:
                committed_proc_by_unit[unit] += c_qty
            warnings.update(sugg.reasoning_trace.data_quality_warnings)

        if insufficient:
            insufficient_facilities += 1
            warnings.add("Facility lacks complete consumption/forecast history for part of window.")

        crit_high = risk_dist[RiskTier.CRITICAL] + risk_dist[RiskTier.HIGH]
        mean_cov = safe_divide(sum(cov_values), float(len(cov_values))) if cov_values else None
        comp_idx = (
            _build_optional_comparison_index(
                usable_units_present=len(usable_by_unit),
                tracked_count=len(forecasts),
                critical_or_high_count=crit_high,
                at_risk_batches=at_risk_batch_count,
                total_batches=total_batch_count,
                avg_coverage=mean_cov,
                insufficient=insufficient,
                weights=config.comparison_index_weights,
            )
            if config.enable_comparison_index
            else None
        )

        rows.append(
            FacilityPerformanceRow(
                facility_id=fac_id,
                facility_name=fac.facility_name,
                facility_type=fac_type,
                medicines_tracked=len(tracked_meds),
                usable_stock_by_unit=dict(sorted(usable_by_unit.items())),
                expired_stock_by_unit=dict(sorted(expired_by_unit.items())),
                stockout_risk_distribution=risk_dist,
                average_days_of_cover_same_unit=avg_doc,
                average_days_of_cover_note=avg_doc_note,
                critical_or_high_risk_medicine_count=crit_high,
                at_risk_expiry_batch_count=at_risk_batch_count,
                projected_wastage_by_unit=dict(sorted(proj_wastage_by_unit.items())),
                redistribution_proposals_outbound=len(prop_out),
                redistribution_proposals_inbound=len(prop_in),
                approved_inbound_transfers=app_in,
                approved_outbound_transfers=app_out,
                completed_simulated_transfers=completed_trf,
                unresolved_recipient_needs_by_unit=dict(sorted(unresolved_by_unit.items())),
                procurement_suggestion_count=len(suggs),
                committed_procurement_by_unit=dict(sorted(committed_proc_by_unit.items())),
                data_quality_warnings=tuple(sorted(warnings)),
                insufficient_record_label=insufficient,
                network_dependency_finding_count=m08_findings_by_fac[fac_id],
                comparison_index=comp_idx,
            )
        )

    sorted_rows = tuple(sorted(rows, key=lambda r: r.facility_id))
    paged_rows, page_meta = paginate_sequence(sorted_rows, pagination)
    return FacilityPerformanceReport(
        report_id=report_id,
        as_of_date=as_of,
        total_facilities_matching_filter=len(sorted_rows),
        facilities_with_insufficient_records=insufficient_facilities,
        rows=paged_rows,
        pagination=page_meta,
    )
