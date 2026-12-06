"""Benchmark for Module 08 Network Bottleneck Intelligence (6 facilities x 24 medicines)."""

import statistics
import time
from collections.abc import Callable

from app.engine.digital_twin import DemandShockEvent, run_scenario_simulation
from app.engine.network_intelligence import (
    NetworkAnalysisConfig,
    analyze_network_bottlenecks,
    build_regional_dependency_graph,
    build_snapshot_aggregation_index,
    compute_all_reachable_pairs,
    create_network_analysis_snapshot,
)
from app.engine.network_intelligence.dependency_analysis import (
    analyze_digital_twin_vulnerabilities,
)
from app.engine.network_intelligence.facility_analysis import analyze_facility_bottlenecks
from app.engine.network_intelligence.redistribution_analysis import (
    analyze_redistribution_bottlenecks,
)
from app.engine.network_intelligence.route_analysis import analyze_route_vulnerabilities
from app.engine.network_intelligence.supplier_analysis import analyze_supplier_dependencies
from app.engine.network_intelligence.systemic_risk import detect_systemic_risks
from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_full_engine_regional_snapshot,
    make_scenario,
)
from tests.engine.network_intelligence.helpers import make_full_regional_network_snapshot


def _bench_stats[T](fn: Callable[[], T], *, warmups: int = 1, repeats: int = 5) -> tuple[T, str]:
    """Run ``warmups`` unmeasured passes followed by ``repeats`` timed passes."""
    for _ in range(warmups):
        _ = fn()
    samples: list[float] = []
    out: T | None = None
    for _ in range(repeats):
        t0 = time.perf_counter()
        out = fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    assert out is not None
    stats = (
        f"med={statistics.median(samples):.2f} ms "
        f"(min={min(samples):.2f}, mean={statistics.mean(samples):.2f}, max={max(samples):.2f})"
    )
    return out, stats


def main() -> None:
    """Measure component and full-pipeline timings across a 6x24x90d synthetic network."""
    import datetime

    dt_snap = make_full_engine_regional_snapshot(
        n_facilities=6, n_medicines=24, history_days=90, horizon_days=30
    )
    dt_res = run_scenario_simulation(
        dt_snap,
        make_scenario(
            dt_snap,
            scenario_id="BENCH-SURGE",
            events=(
                DemandShockEvent(
                    event_id="BENCH-SHOCK",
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

    t_s0 = time.perf_counter()
    snap = make_full_regional_network_snapshot(n_facilities=6, n_medicines=24, history_days=90)
    snap = snap.model_copy(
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
    synth_ms = (time.perf_counter() - t_s0) * 1000.0

    cfg = NetworkAnalysisConfig()
    fp_snap, st_val = _bench_stats(lambda: create_network_analysis_snapshot(snap))
    idx, st_agg = _bench_stats(
        lambda: build_snapshot_aggregation_index(snapshot=fp_snap, config=cfg)
    )
    fac_out, st_fac = _bench_stats(
        lambda: analyze_facility_bottlenecks(snapshot=fp_snap, index=idx, config=cfg)
    )
    sup_out, st_sup = _bench_stats(
        lambda: analyze_supplier_dependencies(snapshot=fp_snap, index=idx, config=cfg)
    )
    graph, st_grp = _bench_stats(lambda: build_regional_dependency_graph(snapshot=fp_snap))
    route_out, st_rte = _bench_stats(
        lambda: analyze_route_vulnerabilities(snapshot=fp_snap, index=idx, graph=graph, config=cfg)
    )
    _, st_edg = _bench_stats(lambda: compute_all_reachable_pairs(graph))
    _, st_red = _bench_stats(
        lambda: analyze_redistribution_bottlenecks(snapshot=fp_snap, index=idx, config=cfg)
    )
    dt_out, st_dt = _bench_stats(
        lambda: analyze_digital_twin_vulnerabilities(snapshot=fp_snap, graph=graph, config=cfg)
    )
    _, st_sys = _bench_stats(
        lambda: detect_systemic_risks(
            snapshot=fp_snap,
            index=idx,
            graph=graph,
            config=cfg,
            facility_out=fac_out,
            supplier_out=sup_out,
            route_out=route_out,
            dt_out=dt_out,
        )
    )
    t_cold0 = time.perf_counter()
    cold_rpt = analyze_network_bottlenecks(snap, cfg)
    cold_ms = (time.perf_counter() - t_cold0) * 1000.0
    rpt, st_full = _bench_stats(lambda: analyze_network_bottlenecks(snap, cfg))

    print(
        f"Network: {len(snap.facilities)} facilities x {len(snap.medicines)} medicines "
        f"({len(idx.all_pairs)} pairs, {len(snap.transit_links)} links, "
        f"{len(snap.inventory_observations)} inv obs)"
    )
    print(f"0. Synthetic M01-M08 fixture build: {synth_ms:.2f} ms")
    print(f"1. Snapshot validation & fingerprint: {st_val}")
    print(f"2. Observation aggregation index: {st_agg}")
    print(f"3. Facility analysis: {st_fac}")
    print(f"4. Supplier analysis: {st_sup}")
    print(f"5. Route graph construction: {st_grp}")
    print(f"6. Directed reachability check: {st_edg}")
    print(f"7. Route & edge-removal analysis: {st_rte}")
    print(f"8. Redistribution bottleneck analysis: {st_red}")
    print(f"9. Systemic risk chain detection: {st_sys}")
    print(f"10a. Full network report [cold]: {cold_ms:.2f} ms (findings={len(cold_rpt.findings)})")
    print(f"10b. Full network report [1w+5r]: {st_full} (findings={len(rpt.findings)})")


if __name__ == "__main__":
    main()
