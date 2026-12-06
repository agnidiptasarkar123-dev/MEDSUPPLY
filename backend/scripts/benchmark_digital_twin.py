"""Benchmark for Module 07 Digital Twin engine (6 facilities x 24 medicines)."""

import datetime
import statistics
import time
from collections.abc import Callable

from app.engine.digital_twin import (
    DemandShockEvent,
    HypotheticalProcurementIntervention,
    HypotheticalTransferIntervention,
    ScenarioEvent,
    ScenarioIntervention,
    SupplierDelayEvent,
    TransportDisruptionEvent,
    compare_scenarios,
    compute_snapshot_fingerprint,
    create_digital_twin_snapshot,
    run_baseline_simulation,
    run_scenario_simulation,
)
from app.engine.digital_twin.scenario import ScenarioDefinition
from tests.engine.digital_twin.helpers import AS_OF, make_full_engine_regional_snapshot


def _bench_stats[T](fn: Callable[[], T], *, warmups: int = 1, repeats: int = 5) -> tuple[T, str]:
    """Run ``warmups`` unmeasured passes followed by ``repeats`` timed passes."""
    for _ in range(warmups):
        _ = fn()
    samples: list[float] = []
    out: T | None = None
    for _ in range(repeats):
        start = time.perf_counter()
        out = fn()
        samples.append((time.perf_counter() - start) * 1000.0)
    assert out is not None
    stats = (
        f"med={statistics.median(samples):.2f} ms "
        f"(min={min(samples):.2f}, mean={statistics.mean(samples):.2f}, max={max(samples):.2f})"
    )
    return out, stats


def main() -> None:
    """Measure end-to-end Digital Twin timing across all 9 benchmark scenarios."""
    t0 = time.perf_counter()
    snap = make_full_engine_regional_snapshot(
        n_facilities=6,
        n_medicines=24,
        history_days=90,
        horizon_days=30,
        as_of_date=AS_OF,
        with_expiry_summaries=True,
    )
    snap_create_ms = (time.perf_counter() - t0) * 1000.0

    # Rebuild identical snapshot wrapper timing
    t_wrap0 = time.perf_counter()
    _ = create_digital_twin_snapshot(
        snapshot_id="BENCH-SNAP-WRAP",
        as_of_date=snap.metadata.as_of_date,
        source_version=snap.metadata.source_version,
        simulator_seed=snap.metadata.simulator_seed,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=snap.batches,
        forecasts=snap.forecasts,
        consumption_histories=snap.consumption_histories,
        expiry_summaries=snap.expiry_summaries,
        transit_links=snap.transit_links,
        suppliers=snap.suppliers,
        inbound_shipments=snap.inbound_shipments,
    )
    wrap_ms = (time.perf_counter() - t_wrap0) * 1000.0

    t_fp0 = time.perf_counter()
    _ = compute_snapshot_fingerprint(snap)
    fp_ms = (time.perf_counter() - t_fp0) * 1000.0

    t_base0 = time.perf_counter()
    base_res = run_baseline_simulation(snap, simulation_horizon_days=30)
    base_ms = (time.perf_counter() - t_base0) * 1000.0

    def _sc(
        sid: str,
        events: tuple[ScenarioEvent, ...] = (),
        interventions: tuple[ScenarioIntervention, ...] = (),
    ) -> ScenarioDefinition:
        return ScenarioDefinition(
            scenario_id=sid,
            scenario_name=f"Benchmark {sid}",
            description=f"Synthetic 6x24 benchmark scenario {sid}",
            base_snapshot_id=snap.metadata.snapshot_id,
            base_snapshot_fingerprint=snap.metadata.snapshot_fingerprint,
            simulation_start_date=AS_OF,
            simulation_horizon_days=30,
            events=events,
            interventions=interventions,
        )

    shock_events = tuple(
        DemandShockEvent(
            event_id=f"DS-{idx}",
            facility_id="FAC-02",
            medicine_id=f"MED-{idx + 1:02d}",
            start_date=AS_OF,
            end_date=AS_OF + datetime.timedelta(days=10),
            demand_multiplier=1.4,
        )
        for idx in range(10)
    )
    sc_demand = _sc("DEMAND-SHOCK", events=shock_events)
    t_dem0 = time.perf_counter()
    _ = run_scenario_simulation(snap, sc_demand)
    dem_ms = (time.perf_counter() - t_dem0) * 1000.0

    delay_events = tuple(
        SupplierDelayEvent(
            event_id=f"SD-{idx}",
            supplier_id=f"SUP-{idx + 1:02d}",
            inbound_shipment_id=f"INB-FAC-02-MED-{idx + 1:02d}",
            effective_date=AS_OF,
            additional_delay_days=4,
        )
        for idx in range(4)
    )
    sc_delay = _sc("SUPPLIER-DELAY", events=delay_events)
    t_del0 = time.perf_counter()
    _ = run_scenario_simulation(snap, sc_delay)
    del_ms = (time.perf_counter() - t_del0) * 1000.0

    trans_events = (
        TransportDisruptionEvent(
            event_id="TD-1",
            transit_link_id="LNK-01-02",
            start_date=AS_OF,
            end_date=AS_OF + datetime.timedelta(days=5),
            route_blocked=False,
            additional_transit_days=2,
            capacity_multiplier=0.7,
        ),
        TransportDisruptionEvent(
            event_id="TD-2",
            transit_link_id="LNK-01-03",
            start_date=AS_OF,
            end_date=AS_OF + datetime.timedelta(days=5),
            route_blocked=True,
        ),
    )
    sc_trans = _sc("TRANSPORT-DISRUPTION", events=trans_events)
    t_trn0 = time.perf_counter()
    _ = run_scenario_simulation(snap, sc_trans)
    trn_ms = (time.perf_counter() - t_trn0) * 1000.0

    # Combined 16-event scenario + interventions
    comb_events = shock_events + delay_events + trans_events
    comb_ivs = (
        HypotheticalTransferIntervention(
            intervention_id="IV-TRF-1",
            from_facility_id="FAC-01",
            to_facility_id="FAC-02",
            medicine_id="MED-01",
            batch_id="B-FAC-01-MED-01",
            link_id="LNK-01-02",
            quantity=40,
            scheduled_dispatch_date=AS_OF,
        ),
        HypotheticalProcurementIntervention(
            intervention_id="IV-PRC-1",
            facility_id="FAC-02",
            medicine_id="MED-01",
            supplier_id="SUP-01",
            quantity=100,
            assumed_order_date=AS_OF,
        ),
    )
    sc_comb = _sc("COMBINED-16EV", events=comb_events, interventions=comb_ivs)
    t_cmb0 = time.perf_counter()
    cmb_res = run_scenario_simulation(snap, sc_comb)
    cmb_ms = (time.perf_counter() - t_cmb0) * 1000.0

    t_cmp0 = time.perf_counter()
    multi = compare_scenarios(snap, (sc_demand, sc_delay, sc_trans, sc_comb))
    multi_ms = (time.perf_counter() - t_cmp0) * 1000.0

    _, stat_base = _bench_stats(lambda: run_baseline_simulation(snap, simulation_horizon_days=30))
    _, stat_cmb = _bench_stats(lambda: run_scenario_simulation(snap, sc_comb))
    _, stat_multi = _bench_stats(
        lambda: compare_scenarios(snap, (sc_demand, sc_delay, sc_trans, sc_comb))
    )

    print(f"Network pairs: {len(snap.forecasts)} (6 facilities x 24 medicines, 30 days)")
    print(f"1a. Full M01+M02 snapshot synthesis + creation: {snap_create_ms:.2f} ms")
    print(f"1b. Precomputed snapshot wrap + validation: {wrap_ms:.2f} ms")
    print(f"2. Snapshot SHA-256 fingerprinting: {fp_ms:.2f} ms")
    unmet_b = base_res.scenario_metrics.total_unmet_demand_units
    print(f"3. Baseline simulation (30d) [cold]: {base_ms:.2f} ms (unmet={unmet_b:.2f})")
    print(f"3b. Baseline simulation (30d) [1w+5r]: {stat_base}")
    print(f"4. Demand shock simulation (10 events): {dem_ms:.2f} ms")
    print(f"5. Supplier delay simulation (4 events): {del_ms:.2f} ms")
    print(f"6. Transport disruption simulation (2 events): {trn_ms:.2f} ms")
    print(f"7+8. Combined scenario (16 events) [cold]: {cmb_ms:.2f} ms")
    print(f"7+8b. Combined scenario (16 events) [1w+5r]: {stat_cmb}")
    print(f"     headline={cmb_res.comparison.summary_headline}")
    print(
        f"9. Multi-scenario compare (4 ranked, best={multi.best_scenario_id}) "
        f"[cold={multi_ms:.2f} ms, 1w+5r={stat_multi}]"
    )


if __name__ == "__main__":
    main()
