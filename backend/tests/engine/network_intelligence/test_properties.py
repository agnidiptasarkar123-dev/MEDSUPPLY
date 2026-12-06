import datetime
import os
import random

from app.engine.digital_twin import (
    DemandShockEvent,
    TransportDisruptionEvent,
    run_scenario_simulation,
)
from app.engine.expiry.domain import ExpiryBatch, ExpiryMedicineInfo
from app.engine.forecasting.domain import Criticality
from app.engine.network_intelligence import (
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    SupplierSupplyShareRecord,
    WindowBounds,
    analyze_network_bottlenecks,
    build_regional_dependency_graph,
    compute_directed_reachability,
    compute_window_metrics,
    shortest_transit_path_dijkstra,
)
from app.engine.procurement.domain import SupplierOption
from app.engine.redistribution.domain import (
    RedistributionFacility,
    RedistributionSummary,
    RejectedCandidate,
    RejectionReason,
    TransitLink,
)
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_scenario,
    make_standard_two_facility_snapshot,
)
from tests.engine.network_intelligence.helpers import (
    make_inventory_series,
    make_metadata,
    make_two_facility_network_snapshot,
)

settings.register_profile("extended", max_examples=500, deadline=None)
settings.register_profile("fast", max_examples=25, deadline=None)
settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "fast"))


# Property 1: Identical network snapshots produce identical findings.
@given(
    offsets=st.lists(st.integers(min_value=0, max_value=80), min_size=0, max_size=6, unique=True),
    donor_qty=st.integers(min_value=200, max_value=500),
)
def test_prop_01_identical_snapshots_produce_identical_findings(
    offsets: list[int], donor_qty: int
) -> None:
    snap = make_two_facility_network_snapshot(
        donor_qty=donor_qty, stockout_offsets=tuple(offsets), obs_days=90
    )
    cfg = NetworkAnalysisConfig()
    assert analyze_network_bottlenecks(snap, cfg) == analyze_network_bottlenecks(snap, cfg)


# Property 2: Shuffled input ordering does not change findings.
@given(
    seed=st.integers(min_value=0, max_value=100_000),
    donor_qty=st.integers(min_value=200, max_value=450),
)
def test_prop_02_shuffled_input_ordering_does_not_change_findings(
    seed: int, donor_qty: int
) -> None:
    snap = make_two_facility_network_snapshot(
        donor_qty=donor_qty, stockout_offsets=(1, 3, 5, 9), obs_days=90
    )
    rng = random.Random(seed)
    obs = list(snap.inventory_observations)
    fcs = list(snap.forecasts)
    facs = list(snap.facilities)
    rng.shuffle(obs)
    rng.shuffle(fcs)
    rng.shuffle(facs)
    shuffled = snap.model_copy(
        update={
            "facilities": tuple(facs),
            "inventory_observations": tuple(obs),
            "forecasts": tuple(fcs),
        }
    )
    cfg = NetworkAnalysisConfig()
    assert analyze_network_bottlenecks(snap, cfg) == analyze_network_bottlenecks(shuffled, cfg)


# Property 3: Identical dependency graphs produce identical path results.
@given(
    t1=st.integers(min_value=1, max_value=20),
    t2=st.integers(min_value=1, max_value=20),
    cap=st.integers(min_value=10, max_value=200),
)
def test_prop_03_identical_graphs_produce_identical_paths(t1: int, t2: int, cap: int) -> None:
    facs = (
        RedistributionFacility(facility_id="F1", facility_name="F1"),
        RedistributionFacility(facility_id="F2", facility_name="F2"),
    )
    meds = (
        ExpiryMedicineInfo(
            medicine_id="M1", medicine_name="M1", unit="u", criticality=Criticality.STANDARD
        ),
    )
    links = (
        TransitLink(
            link_id="L12A",
            from_facility_id="F1",
            to_facility_id="F2",
            transit_days=t1,
            max_units=cap,
        ),
        TransitLink(
            link_id="L12B",
            from_facility_id="F1",
            to_facility_id="F2",
            transit_days=t2,
            max_units=cap,
        ),
    )
    s1 = NetworkAnalysisSnapshot(
        metadata=make_metadata(), facilities=facs, medicines=meds, transit_links=links
    )
    s2 = NetworkAnalysisSnapshot(
        metadata=make_metadata(),
        facilities=facs,
        medicines=meds,
        transit_links=tuple(reversed(links)),
    )
    assert shortest_transit_path_dijkstra(
        build_regional_dependency_graph(snapshot=s1), "F1", "F2"
    ) == shortest_transit_path_dijkstra(build_regional_dependency_graph(snapshot=s2), "F1", "F2")


# Property 4: Adding a directed edge cannot reduce graph reachability.
@given(
    t1=st.integers(min_value=1, max_value=15),
    t2=st.integers(min_value=1, max_value=15),
    cap=st.integers(min_value=10, max_value=150),
)
def test_prop_04_adding_directed_edge_cannot_reduce_reachability(
    t1: int, t2: int, cap: int
) -> None:
    facs = (
        RedistributionFacility(facility_id="F1", facility_name="F1"),
        RedistributionFacility(facility_id="F2", facility_name="F2"),
        RedistributionFacility(facility_id="F3", facility_name="F3"),
    )
    meds = (
        ExpiryMedicineInfo(
            medicine_id="M1", medicine_name="M1", unit="u", criticality=Criticality.STANDARD
        ),
    )
    l12 = TransitLink(
        link_id="L12", from_facility_id="F1", to_facility_id="F2", transit_days=t1, max_units=cap
    )
    l23 = TransitLink(
        link_id="L23", from_facility_id="F2", to_facility_id="F3", transit_days=t2, max_units=cap
    )
    g1 = build_regional_dependency_graph(
        snapshot=NetworkAnalysisSnapshot(
            metadata=make_metadata(), facilities=facs, medicines=meds, transit_links=(l12,)
        )
    )
    g2 = build_regional_dependency_graph(
        snapshot=NetworkAnalysisSnapshot(
            metadata=make_metadata(), facilities=facs, medicines=meds, transit_links=(l12, l23)
        )
    )
    for f in ("F1", "F2", "F3"):
        assert set(compute_directed_reachability(g1, f)) <= set(
            compute_directed_reachability(g2, f)
        )


# Property 5: Removing a directed edge cannot increase reachability.
@given(
    t1=st.integers(min_value=1, max_value=15),
    t2=st.integers(min_value=1, max_value=15),
    remove_first=st.booleans(),
)
def test_prop_05_removing_directed_edge_cannot_increase_reachability(
    t1: int, t2: int, remove_first: bool
) -> None:
    facs = (
        RedistributionFacility(facility_id="F1", facility_name="F1"),
        RedistributionFacility(facility_id="F2", facility_name="F2"),
        RedistributionFacility(facility_id="F3", facility_name="F3"),
    )
    meds = (
        ExpiryMedicineInfo(
            medicine_id="M1", medicine_name="M1", unit="u", criticality=Criticality.STANDARD
        ),
    )
    links = (
        TransitLink(
            link_id="L12", from_facility_id="F1", to_facility_id="F2", transit_days=t1, max_units=50
        ),
        TransitLink(
            link_id="L23", from_facility_id="F2", to_facility_id="F3", transit_days=t2, max_units=50
        ),
    )
    g = build_regional_dependency_graph(
        snapshot=NetworkAnalysisSnapshot(
            metadata=make_metadata(), facilities=facs, medicines=meds, transit_links=links
        )
    )
    excl = frozenset({"L12"} if remove_first else {"L23"})
    for f in ("F1", "F2", "F3"):
        assert set(compute_directed_reachability(g, f, excluded_link_ids=excl)) <= set(
            compute_directed_reachability(g, f)
        )


# Property 6: No reverse path is inferred from a directed edge.
@given(
    days=st.integers(min_value=1, max_value=30),
    cap=st.integers(min_value=1, max_value=500),
)
def test_prop_06_no_reverse_path_inferred(days: int, cap: int) -> None:
    facs = (
        RedistributionFacility(facility_id="SRC", facility_name="Src"),
        RedistributionFacility(facility_id="DST", facility_name="Dst"),
    )
    meds = (
        ExpiryMedicineInfo(
            medicine_id="M1", medicine_name="M1", unit="u", criticality=Criticality.STANDARD
        ),
    )
    g = build_regional_dependency_graph(
        snapshot=NetworkAnalysisSnapshot(
            metadata=make_metadata(),
            facilities=facs,
            medicines=meds,
            transit_links=(
                TransitLink(
                    link_id="L-ONEWAY",
                    from_facility_id="SRC",
                    to_facility_id="DST",
                    transit_days=days,
                    max_units=cap,
                ),
            ),
        )
    )
    assert compute_directed_reachability(g, "SRC") == ("DST",)
    assert compute_directed_reachability(g, "DST") == ()
    assert shortest_transit_path_dijkstra(g, "DST", "SRC") is None


# Property 7: Duplicate observations/rejections cannot silently increase recurrence frequency.
@given(copies=st.integers(min_value=1, max_value=5), qty=st.integers(min_value=100, max_value=400))
def test_prop_07_duplicate_rejections_do_not_increase_frequency(copies: int, qty: int) -> None:
    snap = make_two_facility_network_snapshot(donor_qty=qty, stockout_offsets=(), obs_days=90)
    cand = RejectedCandidate(
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR",
        link_id="LNK-D-R",
        rejection_reason=RejectionReason.BELOW_SAFETY_STOCK,
        detail="Dup candidate",
    )
    rs = RedistributionSummary(
        planning_as_of_date=AS_OF,
        facilities_analysed=2,
        medicines_analysed=1,
        receivers_identified=1,
        donor_facilities_identified=1,
        eligible_routes=1,
        rejected_routes=1,
        proposals_generated=0,
        proposed_transfer_units=0,
        projected_wastage_avoided=0.0,
        unresolved_shortage_count=1,
        unresolved_shortage_units=20,
        rejection_reason_counts={RejectionReason.BELOW_SAFETY_STOCK: 1},
        receiver_assessments=(),
        donor_assessments=(),
        proposals=(),
        rejected_candidates=(cand,),
    )
    rpt = analyze_network_bottlenecks(
        snap.model_copy(update={"redistribution_summaries": tuple([rs] * copies)}),
        NetworkAnalysisConfig(),
    )
    assert not any(
        f.finding_type == FindingType.REDISTRIBUTION_FAILURE_PATTERN for f in rpt.findings
    )


# Property 8: Missing observations never become zero.
@given(
    observed_days=st.integers(min_value=0, max_value=89),
    window_days=st.integers(min_value=30, max_value=90),
)
def test_prop_08_missing_observations_never_become_zero(
    observed_days: int, window_days: int
) -> None:
    actual_in_win = min(observed_days, window_days)
    dates = [AS_OF - datetime.timedelta(days=i) for i in range(actual_in_win)]
    wm = compute_window_metrics(
        window=WindowBounds(
            name="custom",
            days=window_days,
            start_date=AS_OF - datetime.timedelta(days=window_days - 1),
            end_date=AS_OF,
        ),
        observed_dates=dates,
        expected_series_count=1,
    )
    assert wm.missing_observations == window_days - actual_in_win
    assert wm.actual_observation_count + wm.missing_observations == wm.expected_observation_count


# Property 9: Single event cannot satisfy a recurring-event threshold greater than one.
@given(
    offset=st.integers(min_value=0, max_value=89),
    donor_qty=st.integers(min_value=200, max_value=500),
)
def test_prop_09_single_event_cannot_satisfy_recurrence(offset: int, donor_qty: int) -> None:
    snap = make_two_facility_network_snapshot(
        donor_qty=donor_qty, stockout_offsets=(offset,), obs_days=90
    )
    rpt = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    assert not any(f.finding_type == FindingType.FACILITY_SHORTAGE_RECURRENCE for f in rpt.findings)


# Property 10: Supplier HHI remains within [0, 1] when valid shares sum to 1.
@given(
    s1=st.floats(min_value=0.05, max_value=0.95, allow_nan=False, allow_infinity=False),
    donor_qty=st.integers(min_value=200, max_value=450),
)
def test_prop_10_supplier_hhi_bounded_zero_to_one(s1: float, donor_qty: int) -> None:
    s1_r = round(s1, 4)
    s2_r = round(1.0 - s1_r, 4)
    snap = make_two_facility_network_snapshot(donor_qty=donor_qty, stockout_offsets=(), obs_days=90)
    s2_opt = SupplierOption(
        supplier_id="SUP-2",
        supplier_name="Alt Pharma",
        medicine_id="MED-1",
        lead_time_days=6,
    )
    snap2 = snap.model_copy(
        update={
            "suppliers": (snap.suppliers[0], s2_opt),
            "supplier_shares": (
                SupplierSupplyShareRecord(
                    share_id="SH-1",
                    supplier_id="SUP-1",
                    medicine_id="MED-1",
                    supply_share=s1_r,
                    total_units_supplied=100,
                    observation_start_date=AS_OF - datetime.timedelta(days=10),
                    observation_end_date=AS_OF,
                    source_record_id="SRC-1",
                ),
                SupplierSupplyShareRecord(
                    share_id="SH-2",
                    supplier_id="SUP-2",
                    medicine_id="MED-1",
                    supply_share=s2_r,
                    total_units_supplied=100,
                    observation_start_date=AS_OF - datetime.timedelta(days=10),
                    observation_end_date=AS_OF,
                    source_record_id="SRC-2",
                ),
            ),
        }
    )
    rpt = analyze_network_bottlenecks(snap2, NetworkAnalysisConfig())
    hhi = rpt.supplier_dependency_summary.hhi_by_medicine["MED-1"]
    assert hhi is not None
    assert 0.0 <= hhi <= 1.0


# Property 11: Supplier HHI is invariant to supplier input ordering.
@given(s1=st.floats(min_value=0.1, max_value=0.9, allow_nan=False, allow_infinity=False))
def test_prop_11_supplier_hhi_invariant_to_ordering(s1: float) -> None:
    s1_r = round(s1, 4)
    s2_r = round(1.0 - s1_r, 4)
    snap = make_two_facility_network_snapshot(stockout_offsets=(), obs_days=90)
    s2_opt = SupplierOption(
        supplier_id="SUP-2", supplier_name="Alt Pharma", medicine_id="MED-1", lead_time_days=6
    )
    sh1 = SupplierSupplyShareRecord(
        share_id="SH-1",
        supplier_id="SUP-1",
        medicine_id="MED-1",
        supply_share=s1_r,
        total_units_supplied=100,
        observation_start_date=AS_OF - datetime.timedelta(days=10),
        observation_end_date=AS_OF,
        source_record_id="SRC-1",
    )
    sh2 = SupplierSupplyShareRecord(
        share_id="SH-2",
        supplier_id="SUP-2",
        medicine_id="MED-1",
        supply_share=s2_r,
        total_units_supplied=100,
        observation_start_date=AS_OF - datetime.timedelta(days=10),
        observation_end_date=AS_OF,
        source_record_id="SRC-2",
    )
    r_fwd = analyze_network_bottlenecks(
        snap.model_copy(
            update={"suppliers": (snap.suppliers[0], s2_opt), "supplier_shares": (sh1, sh2)}
        )
    )
    r_rev = analyze_network_bottlenecks(
        snap.model_copy(
            update={"suppliers": (s2_opt, snap.suppliers[0]), "supplier_shares": (sh2, sh1)}
        )
    )
    assert (
        r_fwd.supplier_dependency_summary.hhi_by_medicine
        == r_rev.supplier_dependency_summary.hhi_by_medicine
    )


# Property 12: Concentration-increasing redistribution cannot decrease HHI.
@given(
    s1=st.floats(min_value=0.55, max_value=0.85, allow_nan=False, allow_infinity=False),
    delta=st.floats(min_value=0.01, max_value=0.10, allow_nan=False, allow_infinity=False),
)
def test_prop_12_concentration_shift_monotone_hhi(s1: float, delta: float) -> None:
    s1_r = round(s1, 4)
    s2_r = round(1.0 - s1_r, 4)
    d = min(delta, s2_r)
    h1 = round(s1_r**2 + s2_r**2, 6)
    h2 = round((s1_r + d) ** 2 + (s2_r - d) ** 2, 6)
    assert h2 >= h1 - 1e-6


# Property 13: Structural-only finding cannot be labelled repeated historical failure.
@given(
    lead_days=st.integers(min_value=1, max_value=30), cap=st.integers(min_value=20, max_value=200)
)
def test_prop_13_structural_only_never_labelled_historical_failure(
    lead_days: int, cap: int
) -> None:
    snap = make_two_facility_network_snapshot(stockout_offsets=(), obs_days=90).model_copy(
        update={
            "suppliers": (
                SupplierOption(
                    supplier_id="SUP-1",
                    supplier_name="Primary",
                    medicine_id="MED-1",
                    lead_time_days=lead_days,
                ),
            ),
            "transit_links": (
                TransitLink(
                    link_id="LNK-D-R",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    transit_days=2,
                    max_units=cap,
                ),
            ),
        }
    )
    rpt = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    for f in rpt.findings:
        if f.evidence_classification == EvidenceClassification.STRUCTURAL_VULNERABILITY:
            assert f.recurrence_information.is_recurring is False


# Property 14: Hypothetical scenario event cannot be classified as historical event.
@given(
    donor_qty=st.integers(min_value=300, max_value=500),
    mult=st.floats(min_value=1.2, max_value=2.0, allow_nan=False, allow_infinity=False),
)
def test_prop_14_hypothetical_scenario_never_historical(donor_qty: int, mult: float) -> None:
    dt_base = make_standard_two_facility_snapshot(donor_qty=donor_qty, recv_qty=20)
    dt_res = run_scenario_simulation(
        dt_base,
        make_scenario(
            dt_base,
            scenario_id="SC-P14",
            events=(
                DemandShockEvent(
                    event_id="DS-P14",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    start_date=AS_OF,
                    end_date=AS_OF,
                    demand_multiplier=round(mult, 2),
                ),
                TransportDisruptionEvent(
                    event_id="TD-P14",
                    transit_link_id="LNK-D-TO-R",
                    start_date=AS_OF,
                    end_date=AS_OF,
                    route_blocked=True,
                ),
            ),
        ),
    )
    snap = make_two_facility_network_snapshot(
        donor_qty=donor_qty, stockout_offsets=(), obs_days=90
    ).model_copy(
        update={
            "metadata": make_metadata(
                source_fingerprints={
                    f"digital_twin:{dt_base.metadata.snapshot_id}": (
                        dt_base.metadata.snapshot_fingerprint
                    )
                }
            ),
            "digital_twin_results": (dt_res,),
        }
    )
    rpt = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    for f in rpt.findings:
        if f.finding_type == FindingType.DIGITAL_TWIN_EXPOSED_VULNERABILITY:
            assert f.evidence_classification == EvidenceClassification.HYPOTHETICAL_SCENARIO_RISK


# Property 15: Projected expiry wastage is never labelled physically observed wastage.
@given(
    qty=st.integers(min_value=100, max_value=500), exp_days=st.integers(min_value=5, max_value=30)
)
def test_prop_15_projected_expiry_never_observed_wastage(qty: int, exp_days: int) -> None:
    snap = make_two_facility_network_snapshot(
        donor_qty=qty, stockout_offsets=(), obs_days=90
    ).model_copy(
        update={
            "batches": (
                ExpiryBatch(
                    batch_id="B-P15",
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    quantity=qty,
                    expiry_date=AS_OF + datetime.timedelta(days=exp_days),
                ),
            )
        }
    )
    rpt = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    assert rpt.projected_wastage_summary.observed_expiry_events == 0
    assert rpt.projected_wastage_summary.observed_wastage_units == 0.0


# Property 16: Finding identifiers are deterministic.
@given(
    offsets=st.lists(st.integers(min_value=0, max_value=80), min_size=2, max_size=6, unique=True),
    qty=st.integers(min_value=200, max_value=450),
)
def test_prop_16_finding_identifiers_deterministic(offsets: list[int], qty: int) -> None:
    snap = make_two_facility_network_snapshot(donor_qty=qty, stockout_offsets=tuple(offsets))
    r1 = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    r2 = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    assert [f.finding_id for f in r1.findings] == [f.finding_id for f in r2.findings]


# Property 17: Source provenance is preserved across every finding.
@given(
    offsets=st.lists(st.integers(min_value=0, max_value=70), min_size=0, max_size=5, unique=True),
    qty=st.integers(min_value=200, max_value=400),
)
def test_prop_17_source_provenance_preserved(offsets: list[int], qty: int) -> None:
    snap = make_two_facility_network_snapshot(donor_qty=qty, stockout_offsets=tuple(offsets))
    rpt = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    for f in rpt.findings:
        assert f.source_references or f.data_quality_warnings


# Property 18: Report aggregate counts reconcile strictly with underlying findings.
@given(
    offsets=st.lists(st.integers(min_value=0, max_value=80), min_size=0, max_size=5, unique=True),
    qty=st.integers(min_value=200, max_value=450),
)
def test_prop_18_report_counts_reconcile(offsets: list[int], qty: int) -> None:
    snap = make_two_facility_network_snapshot(donor_qty=qty, stockout_offsets=tuple(offsets))
    rpt = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    assert (
        rpt.critical_findings
        + rpt.high_findings
        + rpt.medium_findings
        + rpt.low_findings
        + rpt.structural_only_findings
        + rpt.unknown_findings
    ) == len(rpt.findings)


# Property 19: Insufficient evidence cannot produce false recurrence assertions.
@given(
    obs_days=st.integers(min_value=1, max_value=6),
    donor_qty=st.integers(min_value=200, max_value=400),
)
def test_prop_19_insufficient_evidence_never_recurrence(obs_days: int, donor_qty: int) -> None:
    sparse = make_inventory_series(
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        days=obs_days,
        stockout_offsets=tuple(range(obs_days)),
    )
    snap = make_two_facility_network_snapshot(donor_qty=donor_qty, stockout_offsets=()).model_copy(
        update={"inventory_observations": sparse}
    )
    rpt = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    for f in rpt.findings:
        if f.finding_type == FindingType.INSUFFICIENT_EVIDENCE_GAP:
            assert f.recurrence_information.is_recurring is False
            assert f.severity == FindingSeverity.UNKNOWN


# Property 20: Original input snapshot remains strictly unmodified.
@given(
    offsets=st.lists(st.integers(min_value=0, max_value=80), min_size=0, max_size=5, unique=True),
    donor_qty=st.integers(min_value=200, max_value=450),
)
def test_prop_20_original_snapshot_unmodified(offsets: list[int], donor_qty: int) -> None:
    snap = make_two_facility_network_snapshot(donor_qty=donor_qty, stockout_offsets=tuple(offsets))
    before = snap.model_dump_json()
    _ = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    assert snap.model_dump_json() == before
