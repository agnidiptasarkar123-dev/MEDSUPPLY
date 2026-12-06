import datetime

from app.engine.expiry.domain import ExpiryBatch
from app.engine.network_intelligence import (
    NetworkAnalysisSnapshot,
    RegionalDependencyGraph,
    analyze_link_removal_impact,
    build_regional_dependency_graph,
    compute_all_reachable_pairs,
    compute_directed_reachability,
    compute_fragmentation_components,
    find_alternative_directed_paths,
    shortest_transit_path_dijkstra,
)
from app.engine.redistribution.domain import RedistributionFacility, TransitLink

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.network_intelligence.helpers import (
    make_metadata,
    make_two_facility_network_snapshot,
)


def test_directed_graph_reachability_dijkstra_and_edge_removal() -> None:
    snap = make_two_facility_network_snapshot()
    fac_c = RedistributionFacility(facility_id="FAC-C", facility_name="Clinic C")
    # Also include 2 batches for same pair missing a forecast to test batch fallback edges cleanly
    snap3 = snap.model_copy(
        update={
            "facilities": (*snap.facilities, fac_c),
            "batches": (
                *snap.batches,
                ExpiryBatch(
                    batch_id="B-C1",
                    facility_id="FAC-C",
                    medicine_id="MED-1",
                    quantity=20,
                    expiry_date=AS_OF + datetime.timedelta(days=30),
                ),
                ExpiryBatch(
                    batch_id="B-C2",
                    facility_id="FAC-C",
                    medicine_id="MED-1",
                    quantity=10,
                    expiry_date=AS_OF + datetime.timedelta(days=40),
                ),
            ),
            "transit_links": (
                TransitLink(
                    link_id="L-D-R-SLOW",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    transit_days=8,
                    max_units=100,
                ),
                TransitLink(
                    link_id="L-D-C",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-C",
                    transit_days=2,
                    max_units=60,
                ),
                TransitLink(
                    link_id="L-C-R",
                    from_facility_id="FAC-C",
                    to_facility_id="FAC-RECV",
                    transit_days=2,
                    max_units=80,
                ),
                TransitLink(
                    link_id="L-C-D",
                    from_facility_id="FAC-C",
                    to_facility_id="FAC-DONOR",
                    transit_days=1,
                    max_units=40,
                ),
            ),
        }
    )
    g = build_regional_dependency_graph(snapshot=snap3)

    # Directed semantics: FAC-RECV has zero outbound routes -> reverse NEVER inferred
    assert compute_directed_reachability(g, "FAC-RECV") == ()
    assert compute_directed_reachability(g, "FAC-UNKNOWN") == ()
    assert shortest_transit_path_dijkstra(g, "FAC-RECV", "FAC-DONOR") is None
    assert shortest_transit_path_dijkstra(g, "FAC-UNKNOWN", "FAC-RECV") is None
    assert shortest_transit_path_dijkstra(g, "FAC-DONOR", "FAC-DONOR") is None
    assert compute_directed_reachability(g, "FAC-DONOR") == ("FAC-C", "FAC-RECV")
    assert len(compute_all_reachable_pairs(g)) == 4

    # Dijkstra handles suboptimal paths & cycles deterministically (cost 4 < 8)
    sp = shortest_transit_path_dijkstra(g, "FAC-DONOR", "FAC-RECV")
    assert sp is not None
    assert sp.total_transit_days == 4
    assert sp.bottleneck_capacity_units == 60
    assert [edge.link_id for edge in sp.links] == ["L-D-C", "L-C-R"]

    # Bounded path enumeration handles unknown endpoints, max_hops truncation, and max_paths cap
    assert find_alternative_directed_paths(g, "FAC-UNKNOWN", "FAC-RECV") == ()
    assert find_alternative_directed_paths(g, "FAC-DONOR", "FAC-DONOR") == ()
    assert len(find_alternative_directed_paths(g, "FAC-DONOR", "FAC-RECV", max_hops=1)) == 1
    assert len(find_alternative_directed_paths(g, "FAC-DONOR", "FAC-RECV", max_paths=1)) == 1
    assert len(find_alternative_directed_paths(g, "FAC-DONOR", "FAC-RECV")) == 2

    imp = analyze_link_removal_impact(g, "L-C-R")
    assert imp.direct_pair_alternatives_remaining == 1
    assert imp.isolates_target_completely is False

    # Stale heap entry & complete target isolation on leaf node without alternatives
    fac_leaf = RedistributionFacility(facility_id="FAC-LEAF", facility_name="Leaf Clinic")
    snap_stale = NetworkAnalysisSnapshot(
        metadata=make_metadata(),
        facilities=(*snap3.facilities, fac_leaf),
        medicines=snap3.medicines,
        transit_links=(
            TransitLink(
                link_id="L-DF-FAST",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-C",
                transit_days=1,
                max_units=50,
            ),
            TransitLink(
                link_id="L-DR-DIRECT",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-RECV",
                transit_days=5,
                max_units=50,
            ),
            TransitLink(
                link_id="L-CR-SHRT",
                from_facility_id="FAC-C",
                to_facility_id="FAC-RECV",
                transit_days=2,
                max_units=50,
            ),
            TransitLink(
                link_id="L-R-LEAF",
                from_facility_id="FAC-RECV",
                to_facility_id="FAC-LEAF",
                transit_days=10,
                max_units=50,
            ),
        ),
    )
    g_stale = build_regional_dependency_graph(snapshot=snap_stale)
    sp_leaf = shortest_transit_path_dijkstra(g_stale, "FAC-DONOR", "FAC-LEAF")
    assert sp_leaf is not None
    assert sp_leaf.total_transit_days == 13
    imp_leaf = analyze_link_removal_impact(g_stale, "L-R-LEAF")
    assert imp_leaf.direct_pair_alternatives_remaining == 0
    assert imp_leaf.isolates_target_completely is True

    imp_dr = analyze_link_removal_impact(g, "L-D-R-SLOW")
    assert imp_dr.direct_pair_alternatives_remaining == 1
    assert compute_fragmentation_components(g) == 1

    # Direct empty-facility graph fragmentation guard
    empty_g = RegionalDependencyGraph(
        facility_ids=(),
        medicine_ids=(),
        supplier_ids=(),
        links_by_id={},
        adj={},
        nodes=(),
        edges=(),
    )
    assert compute_fragmentation_components(empty_g) == 0

    # Minimal snapshot without transit links checks 2 isolated components
    no_links_snap = NetworkAnalysisSnapshot(
        metadata=make_metadata(),
        facilities=(snap.facilities[0], snap.facilities[1]),
        medicines=snap.medicines,
    )
    assert (
        compute_fragmentation_components(build_regional_dependency_graph(snapshot=no_links_snap))
        == 2
    )
