from app.engine.reporting.aggregation import ReportAggregationIndex
from app.engine.reporting.constants import EpistemicClassification
from app.engine.reporting.domain import (
    PaginationMeta,
    PaginationSpec,
    ReportFilter,
    ReportSnapshot,
    StockoutRow,
)
from app.engine.reporting.filters import facility_allowed, medicine_allowed, paginate_sequence


def build_stockout_rows(
    snapshot: ReportSnapshot,
    index: ReportAggregationIndex,
    report_filter: ReportFilter,
    pagination: PaginationSpec | None = None,
) -> tuple[tuple[StockoutRow, ...], tuple[StockoutRow, ...], PaginationMeta]:
    """Build deterministic Module 01 forward stockout rows (all + paginated)."""
    rows: list[StockoutRow] = []
    for (fid, mid), fc in index.forecasts_by_pair.items():
        if not facility_allowed(fid, report_filter) or not medicine_allowed(mid, report_filter):
            continue
        if report_filter.risk_tiers and fc.risk_tier not in report_filter.risk_tiers:
            continue
        if (
            report_filter.confidence_statuses
            and fc.confidence_status not in report_filter.confidence_statuses
        ):
            continue
        rows.append(
            StockoutRow(
                facility_id=fc.facility_id,
                facility_name=fc.facility_name,
                medicine_id=fc.medicine_id,
                medicine_name=fc.medicine_name,
                unit=fc.unit,
                usable_stock=fc.usable_stock,
                daily_forecast=fc.forecast_daily_demand,
                days_of_cover=fc.days_of_cover,
                predicted_stockout_date=fc.predicted_stockout_date,
                risk_tier=fc.risk_tier,
                confidence_status=fc.confidence_status,
                observation_coverage=fc.observation_coverage,
                data_quality_warnings=fc.data_quality_warnings,
                evidence_classification=EpistemicClassification.PROJECTED,
            )
        )
    all_rows = tuple(sorted(rows, key=lambda r: (r.facility_id, r.medicine_id)))
    paged, meta = paginate_sequence(all_rows, pagination)
    return all_rows, paged, meta
