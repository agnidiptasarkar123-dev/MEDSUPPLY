from collections import defaultdict

from app.engine.reporting.aggregation import ReportAggregationIndex
from app.engine.reporting.constants import EpistemicClassification
from app.engine.reporting.domain import (
    ExpiryBatchRow,
    ObservedExpiryRow,
    PaginationSpec,
    ReportFilter,
    ReportSnapshot,
    StockoutExpiryReport,
)
from app.engine.reporting.filters import facility_allowed, medicine_allowed, paginate_sequence
from app.engine.reporting.stockout_reports import build_stockout_rows
from app.engine.reporting.validation import compute_canonical_sha256


def build_stockout_expiry_report(
    snapshot: ReportSnapshot,
    index: ReportAggregationIndex,
    report_filter: ReportFilter,
    pagination: PaginationSpec | None = None,
) -> StockoutExpiryReport:
    """Build Category 04 StockoutExpiryReport separating observed wastage from FEFO projections."""
    as_of = snapshot.metadata.as_of_date
    report_id = compute_canonical_sha256(
        "RPT-STKEXP",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    _, stockout_paged, stockout_meta = build_stockout_rows(
        snapshot, index, report_filter, pagination
    )

    already_expired_by_unit: dict[str, int] = defaultdict(int)
    approaching_by_unit: dict[str, int] = defaultdict(int)
    projected_wastage_by_unit: dict[str, float] = defaultdict(float)
    observed_wastage_by_unit: dict[str, float] = defaultdict(float)

    batch_rows: list[ExpiryBatchRow] = []
    for (fid, mid), exp_sum in index.expiry_summaries_by_pair.items():
        if not facility_allowed(fid, report_filter) or not medicine_allowed(mid, report_filter):
            continue
        for br in exp_sum.batch_results:
            if (
                report_filter.recommendation_types
                and br.recommendation.recommendation_type.value
                not in report_filter.recommendation_types
            ):
                continue
            seen_qty_check = br.confidence_status in report_filter.confidence_statuses
            if report_filter.confidence_statuses and not seen_qty_check:
                continue
            is_expired = br.expiry_date < as_of
            if is_expired:
                already_expired_by_unit[br.unit] += br.original_quantity
            elif br.within_expiry_window:
                approaching_by_unit[br.unit] += br.original_quantity
            if br.projected_wastage is not None:
                projected_wastage_by_unit[br.unit] = round(
                    projected_wastage_by_unit[br.unit] + br.projected_wastage,
                    4,
                )
            batch_rows.append(
                ExpiryBatchRow(
                    facility_id=br.facility_id,
                    facility_name=br.facility_name,
                    medicine_id=br.medicine_id,
                    medicine_name=br.medicine_name,
                    unit=br.unit,
                    batch_id=br.batch_id,
                    expiry_date=br.expiry_date,
                    remaining_shelf_life_days=br.days_until_expiry,
                    original_quantity=br.original_quantity,
                    is_already_expired=is_expired,
                    within_expiry_window=br.within_expiry_window,
                    projected_consumption=br.projected_consumed,
                    projected_wastage=br.projected_wastage,
                    expiry_risk=br.expiry_risk,
                    recommendation=br.recommendation.recommendation_type,
                    evidence_classification=EpistemicClassification.PROJECTED,
                )
            )

    observed_rows: list[ObservedExpiryRow] = []
    for eo in snapshot.expiry_observations:
        if not facility_allowed(eo.facility_id, report_filter) or not medicine_allowed(
            eo.medicine_id, report_filter
        ):
            continue
        unit = index.unit_by_medicine[eo.medicine_id]
        observed_wastage_by_unit[unit] = round(
            observed_wastage_by_unit[unit] + eo.observed_wastage_units,
            4,
        )
        observed_rows.append(
            ObservedExpiryRow(
                observation_id=eo.observation_id,
                facility_id=eo.facility_id,
                medicine_id=eo.medicine_id,
                batch_id=eo.batch_id,
                observation_date=eo.observation_date,
                observed_wastage_units=eo.observed_wastage_units,
                unit=unit,
                evidence_classification=EpistemicClassification.OBSERVED,
            )
        )

    sorted_batch_rows = tuple(
        sorted(batch_rows, key=lambda r: (r.facility_id, r.medicine_id, r.expiry_date, r.batch_id))
    )
    expiry_paged, expiry_meta = paginate_sequence(sorted_batch_rows, pagination)
    sorted_obs_rows = tuple(
        sorted(observed_rows, key=lambda r: (r.observation_date, r.facility_id, r.observation_id))
    )

    return StockoutExpiryReport(
        report_id=report_id,
        as_of_date=as_of,
        already_expired_stock_by_unit=dict(sorted(already_expired_by_unit.items())),
        approaching_expiry_stock_by_unit=dict(sorted(approaching_by_unit.items())),
        projected_wastage_by_unit=dict(sorted(projected_wastage_by_unit.items())),
        observed_wastage_by_unit=dict(sorted(observed_wastage_by_unit.items())),
        stockout_rows=stockout_paged,
        stockout_pagination=stockout_meta,
        expiry_batch_rows=expiry_paged,
        expiry_pagination=expiry_meta,
        observed_expiry_rows=sorted_obs_rows,
    )
