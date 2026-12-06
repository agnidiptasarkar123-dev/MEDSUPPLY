from app.engine.digital_twin import (
    DemandShockEvent,
    run_baseline_simulation,
    run_scenario_simulation,
)
from app.engine.network_intelligence import (
    EvidenceClassification,
    FindingType,
    NetworkAnalysisConfig,
    analyze_network_bottlenecks,
)

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_scenario,
    make_standard_two_facility_snapshot,
)
from tests.engine.network_intelligence.helpers import (
    make_metadata,
    make_two_facility_network_snapshot,
)


def test_digital_twin_dependency_integration_stays_hypothetical() -> None:
    dt_snap = make_standard_two_facility_snapshot(donor_qty=400, recv_qty=20)
    shock = DemandShockEvent(
        event_id="SHOCK-DT",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        start_date=AS_OF,
        end_date=AS_OF,
        demand_multiplier=2.5,
    )
    dt_baseline = run_baseline_simulation(dt_snap)
    dt_res = run_scenario_simulation(
        dt_snap,
        make_scenario(dt_snap, scenario_id="SC-DT-SURGE", events=(shock,)),
    )

    net_snap = make_two_facility_network_snapshot(stockout_offsets=()).model_copy(
        update={
            "metadata": make_metadata(
                source_fingerprints={
                    f"digital_twin:{dt_snap.metadata.snapshot_id}": (
                        dt_snap.metadata.snapshot_fingerprint
                    )
                }
            ),
            "digital_twin_snapshots": (dt_snap,),
            "digital_twin_results": (dt_baseline, dt_res),
        }
    )
    rpt = analyze_network_bottlenecks(net_snap, NetworkAnalysisConfig())
    dt_f = [
        f for f in rpt.findings if f.finding_type == FindingType.DIGITAL_TWIN_EXPOSED_VULNERABILITY
    ]
    assert len(dt_f) == 1
    assert dt_f[0].evidence_classification == EvidenceClassification.HYPOTHETICAL_SCENARIO_RISK
    assert dt_f[0].raw_metrics["hypothetical"] is True
    assert dt_f[0].raw_metrics["scenario_fingerprint"] == dt_res.provenance.scenario_fingerprint
    assert rpt.unresolved_shortage_summary.digital_twin_hypothetical_shortage_pairs >= 1
    assert rpt.unresolved_shortage_summary.historical_stockout_events == 0
