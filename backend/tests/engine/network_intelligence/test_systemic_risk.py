from app.engine.digital_twin import TransportDisruptionEvent, run_scenario_simulation
from app.engine.network_intelligence import (
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    analyze_network_bottlenecks,
)
from app.engine.redistribution.domain import RedistributionFacility, TransitLink

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_forecast_response,
    make_scenario,
    make_standard_two_facility_snapshot,
)
from tests.engine.network_intelligence.helpers import (
    make_metadata,
    make_two_facility_network_snapshot,
)


def test_systemic_risk_requires_complete_evidenced_chain() -> None:
    cfg = NetworkAnalysisConfig()

    # Chain present: SUP-1 -> MED-1 -> FAC-DONOR -[LNK-D-R]-> FAC-RECV (recurring shortage)
    snap_chain = make_two_facility_network_snapshot(stockout_offsets=(1, 4, 8), obs_days=90)
    rpt_chain = analyze_network_bottlenecks(snap_chain, cfg)
    spof = [f for f in rpt_chain.findings if f.finding_type == FindingType.SINGLE_POINT_OF_FAILURE]
    assert len(spof) == 1
    assert spof[0].severity == FindingSeverity.CRITICAL
    assert spof[0].evidence_classification == EvidenceClassification.RECURRING_OBSERVED_PATTERN
    assert spof[0].dependency_path is not None
    assert (
        spof[0].dependency_path.description == "SUP-1 -> MED-1 -> FAC-DONOR -[LNK-D-R]-> FAC-RECV"
    )

    # Remove transit link -> systemic chain NOT hallucinated
    snap_no_link = snap_chain.model_copy(update={"transit_links": ()})
    rpt_no_link = analyze_network_bottlenecks(snap_no_link, cfg)
    assert not any(
        f.finding_type in (FindingType.SINGLE_POINT_OF_FAILURE, FindingType.CASCADING_SUPPLY_RISK)
        for f in rpt_no_link.findings
    )

    # Receivers not at risk -> no systemic risk chain emitted
    snap_healthy = make_two_facility_network_snapshot(
        donor_qty=400, recv_qty=400, stockout_offsets=(), obs_days=90
    ).model_copy(
        update={
            "forecasts": (
                make_forecast_response(
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    usable_stock=400,
                    daily_units=5.0,
                    horizon_days=30,
                ),
                make_forecast_response(
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    usable_stock=400,
                    daily_units=5.0,
                    horizon_days=30,
                ),
            )
        }
    )
    rpt_healthy = analyze_network_bottlenecks(snap_healthy, cfg)
    assert not any(
        f.finding_type in (FindingType.SINGLE_POINT_OF_FAILURE, FindingType.CASCADING_SUPPLY_RISK)
        for f in rpt_healthy.findings
    )

    # Donor without stock/forecast + non-fragile alternate route -> no false systemic chain
    fac_empty_donor = RedistributionFacility(facility_id="FAC-EMPTY-D", facility_name="Empty Donor")
    fac_mid = RedistributionFacility(facility_id="FAC-MID", facility_name="Mid Hub")
    snap_alt_routes = NetworkAnalysisSnapshot(
        metadata=make_metadata(),
        facilities=(*snap_chain.facilities, fac_empty_donor, fac_mid),
        medicines=snap_chain.medicines,
        inventory_observations=snap_chain.inventory_observations,
        forecasts=(
            *snap_chain.forecasts,
            make_forecast_response(
                facility_id="FAC-MID",
                medicine_id="MED-1",
                usable_stock=200,
                daily_units=5.0,
                horizon_days=30,
            ),
        ),
        suppliers=snap_chain.suppliers,
        transit_links=(
            TransitLink(
                link_id="L-EMPTY-RECV",
                from_facility_id="FAC-EMPTY-D",
                to_facility_id="FAC-RECV",
                transit_days=2,
                max_units=100,
            ),
            TransitLink(
                link_id="L-DON-RECV",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-RECV",
                transit_days=2,
                max_units=100,
            ),
            TransitLink(
                link_id="L-DON-MID",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-MID",
                transit_days=1,
                max_units=100,
            ),
            TransitLink(
                link_id="L-MID-RECV",
                from_facility_id="FAC-MID",
                to_facility_id="FAC-RECV",
                transit_days=1,
                max_units=100,
            ),
        ),
    )
    rpt_alt = analyze_network_bottlenecks(snap_alt_routes, cfg)
    assert not any(
        f.finding_type == FindingType.SINGLE_POINT_OF_FAILURE
        and "FAC-DONOR" in f.affected_facility_ids
        for f in rpt_alt.findings
    )

    # Scenario route disruption on multi-hop path -> HYPOTHETICAL_SCENARIO_RISK chain
    dt_base = make_standard_two_facility_snapshot(donor_qty=400, recv_qty=20)
    dt_blk = run_scenario_simulation(
        dt_base,
        make_scenario(
            dt_base,
            scenario_id="SC-SYS-HYP",
            events=(
                TransportDisruptionEvent(
                    event_id="TD-HYP-SYS",
                    transit_link_id="LNK-D-TO-R",
                    start_date=AS_OF,
                    end_date=AS_OF,
                    route_blocked=True,
                ),
            ),
        ),
    )
    snap_hyp_chain = snap_alt_routes.model_copy(
        update={
            "metadata": make_metadata(
                source_fingerprints={
                    f"digital_twin:{dt_base.metadata.snapshot_id}": (
                        dt_base.metadata.snapshot_fingerprint
                    )
                }
            ),
            "transit_links": (
                TransitLink(
                    link_id="LNK-D-TO-R",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    transit_days=2,
                    max_units=100,
                ),
                TransitLink(
                    link_id="L-DON-MID",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-MID",
                    transit_days=1,
                    max_units=100,
                ),
                TransitLink(
                    link_id="L-MID-RECV",
                    from_facility_id="FAC-MID",
                    to_facility_id="FAC-RECV",
                    transit_days=1,
                    max_units=100,
                ),
            ),
            "digital_twin_snapshots": (dt_base,),
            "digital_twin_results": (dt_blk,),
        }
    )
    rpt_hyp = analyze_network_bottlenecks(snap_hyp_chain, cfg)
    assert any(
        f.finding_type == FindingType.CASCADING_SUPPLY_RISK
        and f.evidence_classification == EvidenceClassification.HYPOTHETICAL_SCENARIO_RISK
        for f in rpt_hyp.findings
    )
