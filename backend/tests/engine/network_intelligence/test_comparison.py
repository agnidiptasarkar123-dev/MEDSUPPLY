from app.engine.network_intelligence import (
    NetworkAnalysisConfig,
    analyze_network_bottlenecks,
    compare_network_reports,
)

from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot


def test_network_report_comparison_tracks_new_resolved_and_persistent_findings() -> None:
    cfg = NetworkAnalysisConfig()
    snap_ok = make_two_facility_network_snapshot(stockout_offsets=(), obs_days=90)
    snap_bad = make_two_facility_network_snapshot(stockout_offsets=(1, 5, 9, 14), obs_days=90)

    r_ok = analyze_network_bottlenecks(snap_ok, cfg)
    r_bad = analyze_network_bottlenecks(snap_bad, cfg)

    cmp_fwd = compare_network_reports(r_ok, r_bad)
    assert cmp_fwd.critical_delta > 0
    assert len(cmp_fwd.new_finding_ids) >= 1
    assert len(cmp_fwd.persistent_finding_ids) >= 1

    cmp_rev = compare_network_reports(r_bad, r_ok)
    assert cmp_rev.critical_delta < 0
    assert len(cmp_rev.resolved_finding_ids) >= 1
