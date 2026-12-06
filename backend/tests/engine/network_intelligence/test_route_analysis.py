import datetime

from app.engine.digital_twin import (
    TransportDisruptionEvent,
    create_digital_twin_snapshot,
    run_scenario_simulation,
)
from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.network_intelligence import (
    EvidenceClassification,
    FindingType,
    NetworkAnalysisConfig,
    RouteDisruptionObservation,
    analyze_network_bottlenecks,
)
from app.engine.redistribution.domain import RedistributionFacility, TransitLink

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_scenario,
    make_standard_two_facility_snapshot,
)
from tests.engine.network_intelligence.helpers import (
    make_metadata,
    make_two_facility_network_snapshot,
)


def test_directed_route_vulnerability_and_scenario_vs_historical_separation() -> None:
    snap = make_two_facility_network_snapshot()
    cfg = NetworkAnalysisConfig()

    # Scenario with blocked DT route MUST NOT appear as observed REPEATED_ROUTE_DISRUPTION
    dt_base = make_standard_two_facility_snapshot()
    blk_ev = TransportDisruptionEvent(
        event_id="TD-SCEN-BLK",
        transit_link_id="LNK-D-TO-R",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=2),
        route_blocked=True,
    )
    dt_res = run_scenario_simulation(
        dt_base, make_scenario(dt_base, scenario_id="SC-ROUTE-BLK", events=(blk_ev,))
    )
    dt_mapped_snap = create_digital_twin_snapshot(
        snapshot_id="DT-MAP",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=dt_base.facilities,
        medicines=dt_base.medicines,
        batches=dt_base.batches,
        forecasts=dt_base.forecasts,
        transit_links=snap.transit_links,
    )
    snap_dt = snap.model_copy(
        update={
            "metadata": make_metadata(
                source_fingerprints={"digital_twin": dt_mapped_snap.metadata.snapshot_fingerprint}
            ),
            "digital_twin_results": (dt_res,),
        }
    )
    rpt_dt = analyze_network_bottlenecks(snap_dt, cfg)
    assert not any(f.finding_type == FindingType.REPEATED_ROUTE_DISRUPTION for f in rpt_dt.findings)
    dt_findings = [
        f
        for f in rpt_dt.findings
        if f.finding_type == FindingType.DIGITAL_TWIN_EXPOSED_VULNERABILITY
    ]
    assert len(dt_findings) == 1
    assert (
        dt_findings[0].evidence_classification == EvidenceClassification.HYPOTHETICAL_SCENARIO_RISK
    )

    # Add alternative 2-hop directed route FAC-DONOR -> FAC-MID -> FAC-RECV
    # and verified historical disruptions on LNK-D-R
    fac_mid = RedistributionFacility(
        facility_id="FAC-MID", facility_name="Relay Hub", facility_type="hub"
    )
    snap_alt = snap.model_copy(
        update={
            "facilities": (*snap.facilities, fac_mid),
            "transit_links": (
                *snap.transit_links,
                TransitLink(
                    link_id="LNK-D-M",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-MID",
                    transit_days=2,
                    max_units=100,
                ),
                TransitLink(
                    link_id="LNK-M-R",
                    from_facility_id="FAC-MID",
                    to_facility_id="FAC-RECV",
                    transit_days=2,
                    max_units=100,
                ),
            ),
            "route_disruption_observations": (
                RouteDisruptionObservation(
                    observation_id="RO-1",
                    transit_link_id="LNK-D-R",
                    disruption_date=AS_OF - datetime.timedelta(days=10),
                    route_blocked=True,
                    effective_capacity_units=0,
                    source_record_id="SRC-RO-1",
                ),
                RouteDisruptionObservation(
                    observation_id="RO-2",
                    transit_link_id="LNK-D-R",
                    disruption_date=AS_OF - datetime.timedelta(days=4),
                    route_blocked=True,
                    effective_capacity_units=0,
                    source_record_id="SRC-RO-2",
                ),
            ),
        }
    )
    rpt_alt = analyze_network_bottlenecks(snap_alt, cfg)
    assert not any(
        f.finding_type == FindingType.SINGLE_ROUTE_DEPENDENCY
        and "LNK-D-R" in f.affected_transit_link_ids
        for f in rpt_alt.findings
    )
    assert any(
        f.finding_type == FindingType.REPEATED_ROUTE_DISRUPTION
        and "LNK-D-R" in f.affected_transit_link_ids
        for f in rpt_alt.findings
    )

    # Forecast with forecast_daily_demand=None cleanly handled in route demand check
    snap_null_dem = snap.model_copy(
        update={
            "forecasts": (
                snap.forecasts[0].model_copy(
                    update={
                        "confidence_status": ConfidenceStatus.INSUFFICIENT_DATA,
                        "forecast_daily_demand": None,
                        "days_of_cover": None,
                    }
                ),
                snap.forecasts[1],
            )
        }
    )
    rpt_null_dem = analyze_network_bottlenecks(snap_null_dem, cfg)
    assert rpt_null_dem.transportation_vulnerability_summary.total_directed_links == 1
