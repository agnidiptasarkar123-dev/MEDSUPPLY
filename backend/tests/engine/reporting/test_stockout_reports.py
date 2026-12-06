from app.engine.forecasting.domain import RiskTier
from app.engine.reporting import (
    EpistemicClassification,
    ReportFilter,
    generate_operational_report,
)

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_stockout_section_matches_module_01_forecasts() -> None:
    snap = make_full_reporting_snapshot()
    rep = generate_operational_report(snap)
    assert rep.stockout_expiry_report.stockout_pagination.total_items == len(snap.forecasts)

    fc_by_pair = {(f.facility_id, f.medicine_id): f for f in snap.forecasts}
    for row in rep.stockout_expiry_report.stockout_rows:
        src = fc_by_pair[(row.facility_id, row.medicine_id)]
        assert row.usable_stock == src.usable_stock
        assert row.days_of_cover == src.days_of_cover
        assert row.predicted_stockout_date == src.predicted_stockout_date
        assert row.risk_tier == src.risk_tier
        assert row.evidence_classification == EpistemicClassification.PROJECTED

    crit_only = generate_operational_report(
        snap, report_filter=ReportFilter(risk_tiers=(RiskTier.CRITICAL,))
    )
    assert all(
        r.risk_tier == RiskTier.CRITICAL for r in crit_only.stockout_expiry_report.stockout_rows
    )
