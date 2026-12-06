from app.engine.network_intelligence import (
    FindingSeverity,
    NetworkAnalysisConfig,
    analyze_network_bottlenecks,
)

from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot


def test_service_determinism_permutation_invariance_and_reconciliation() -> None:
    snap = make_two_facility_network_snapshot(stockout_offsets=(2, 7, 13), obs_days=90)
    before_json = snap.model_dump_json()

    cfg = NetworkAnalysisConfig()
    r1 = analyze_network_bottlenecks(snap, cfg)
    r2 = analyze_network_bottlenecks(snap, cfg)
    assert r1 == r2

    # Reverse all input sequences
    snap_rev = snap.model_copy(
        update={
            "facilities": tuple(reversed(snap.facilities)),
            "inventory_observations": tuple(reversed(snap.inventory_observations)),
            "consumption_histories": tuple(reversed(snap.consumption_histories)),
            "forecasts": tuple(reversed(snap.forecasts)),
            "batches": tuple(reversed(snap.batches)),
        }
    )
    r_rev = analyze_network_bottlenecks(snap_rev, cfg)
    assert r_rev == r1

    # Totals reconcile strictly with underlying findings
    assert r1.critical_findings == sum(
        1 for f in r1.findings if f.severity == FindingSeverity.CRITICAL
    )
    assert r1.high_findings == sum(1 for f in r1.findings if f.severity == FindingSeverity.HIGH)
    assert r1.medium_findings == sum(1 for f in r1.findings if f.severity == FindingSeverity.MEDIUM)
    assert r1.low_findings == sum(1 for f in r1.findings if f.severity == FindingSeverity.LOW)
    assert r1.structural_only_findings == sum(
        1 for f in r1.findings if f.severity == FindingSeverity.STRUCTURAL_ONLY
    )
    assert r1.unknown_findings == sum(
        1 for f in r1.findings if f.severity == FindingSeverity.UNKNOWN
    )

    # Original snapshot remains strictly unmodified
    assert snap.model_dump_json() == before_json
