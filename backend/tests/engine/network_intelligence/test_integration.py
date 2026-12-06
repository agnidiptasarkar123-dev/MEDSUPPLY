import datetime

from app.engine.digital_twin import DemandShockEvent, run_scenario_simulation
from app.engine.network_intelligence import (
    EvidenceClassification,
    FindingType,
    NetworkAnalysisConfig,
    analyze_network_bottlenecks,
)

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_full_engine_regional_snapshot,
    make_scenario,
)
from tests.engine.network_intelligence.helpers import make_full_regional_network_snapshot


def test_full_six_by_twenty_four_regional_network_integration() -> None:
    dt_snap = make_full_engine_regional_snapshot(
        n_facilities=6, n_medicines=24, history_days=90, horizon_days=30
    )
    dt_res = run_scenario_simulation(
        dt_snap,
        make_scenario(
            dt_snap,
            scenario_id="REG-SURGE",
            events=(
                DemandShockEvent(
                    event_id="REG-SHOCK-1",
                    facility_id="FAC-03",
                    medicine_id="MED-01",
                    start_date=AS_OF,
                    end_date=AS_OF + datetime.timedelta(days=7),
                    demand_multiplier=1.6,
                ),
            ),
            horizon_days=30,
        ),
    )

    snap = make_full_regional_network_snapshot(n_facilities=6, n_medicines=24, history_days=90)
    snap_with_dt = snap.model_copy(
        update={
            "metadata": snap.metadata.model_copy(
                update={
                    "source_fingerprints": {
                        **snap.metadata.source_fingerprints,
                        f"digital_twin:{dt_snap.metadata.snapshot_id}": (
                            dt_snap.metadata.snapshot_fingerprint
                        ),
                    }
                }
            ),
            "digital_twin_snapshots": (dt_snap,),
            "digital_twin_results": (dt_res,),
        }
    )
    report = analyze_network_bottlenecks(snap_with_dt, NetworkAnalysisConfig())

    assert report.facilities_analysed == 6
    assert report.medicines_analysed == 24
    assert len(report.findings) > 20
    assert report.network_dependency_summary.systemic_risk_finding_count >= 1
    assert report.unresolved_shortage_summary.recurring_shortage_pairs >= 1
    assert report.supplier_dependency_summary.single_supplier_medicines >= 1
    assert report.supplier_dependency_summary.high_concentration_medicines >= 1
    assert report.transportation_vulnerability_summary.repeated_historical_disruption_links == 1
    assert any(
        f.finding_type == FindingType.DIGITAL_TWIN_EXPOSED_VULNERABILITY
        and f.evidence_classification == EvidenceClassification.HYPOTHETICAL_SCENARIO_RISK
        for f in report.findings
    )
