"""Benchmark for Module 09 Reporting Engine (6 facilities x 24 medicines)."""

import datetime
import statistics
import time
from collections.abc import Callable

from app.engine.digital_twin import DemandShockEvent, run_scenario_simulation
from app.engine.network_intelligence import NetworkAnalysisConfig, analyze_network_bottlenecks
from app.engine.reporting import (
    PaginationSpec,
    ReportConfig,
    ReportFilter,
    build_report_aggregation_index,
    create_report_snapshot,
    export_all_report_csvs,
    export_report_json,
    export_report_pdf,
    generate_operational_report,
)
from app.engine.reporting.data_quality import build_data_quality_report
from app.engine.reporting.executive import (
    build_executive_narrative,
    build_executive_overview_report,
)
from app.engine.reporting.expiry_reports import build_stockout_expiry_report
from app.engine.reporting.facility_reports import build_facility_performance_report
from app.engine.reporting.governance_reports import build_governance_audit_report
from app.engine.reporting.medicine_reports import build_medicine_performance_report
from app.engine.reporting.network_reports import build_network_vulnerability_report
from app.engine.reporting.procurement_reports import build_procurement_performance_report
from app.engine.reporting.redistribution_reports import build_redistribution_performance_report
from app.engine.reporting.scenario_reports import build_scenario_operational_report
from app.engine.reporting.supplier_reports import build_supplier_performance_report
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
    """Measure all 16 Module 09 benchmark stages over a 6x24x90d synthetic regional snapshot."""
    dt_snap = make_full_engine_regional_snapshot(
        n_facilities=6, n_medicines=24, history_days=90, horizon_days=30
    )
    dt_res = run_scenario_simulation(
        dt_snap,
        make_scenario(
            dt_snap,
            scenario_id="BENCH-SURGE",
            horizon_days=30,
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
        ),
    )
    net_snap = make_full_regional_network_snapshot(n_facilities=6, n_medicines=24, history_days=90)
    net_rep = analyze_network_bottlenecks(net_snap, NetworkAnalysisConfig())

    cfg = ReportConfig()
    rf = ReportFilter()
    pg = PaginationSpec(page=1, page_size=cfg.default_page_size)

    def _build_snap() -> object:
        return create_report_snapshot(
            snapshot_id="REP-BENCH-6X24",
            as_of_date=AS_OF,
            reporting_period_start=AS_OF - datetime.timedelta(days=89),
            reporting_period_end=AS_OF,
            facilities=net_snap.facilities,
            medicines=net_snap.medicines,
            forecasts=net_snap.forecasts,
            batches=net_snap.batches,
            expiry_summaries=net_snap.expiry_summaries,
            inventory_observations=net_snap.inventory_observations,
            consumption_histories=net_snap.consumption_histories,
            transit_links=net_snap.transit_links,
            redistribution_summaries=net_snap.redistribution_summaries,
            suppliers=net_snap.suppliers,
            supplier_deliveries=net_snap.supplier_deliveries,
            supplier_shares=net_snap.supplier_shares,
            inbound_shipments=net_snap.inbound_shipments,
            procurement_summaries=net_snap.procurement_summaries,
            route_disruption_observations=net_snap.route_disruption_observations,
            expiry_observations=net_snap.expiry_observations,
            digital_twin_results=(dt_res,),
            network_report=net_rep,
            config=cfg,
        )

    snap = create_report_snapshot(
        snapshot_id="REP-BENCH-6X24",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=89),
        reporting_period_end=AS_OF,
        facilities=net_snap.facilities,
        medicines=net_snap.medicines,
        forecasts=net_snap.forecasts,
        batches=net_snap.batches,
        expiry_summaries=net_snap.expiry_summaries,
        inventory_observations=net_snap.inventory_observations,
        consumption_histories=net_snap.consumption_histories,
        transit_links=net_snap.transit_links,
        redistribution_summaries=net_snap.redistribution_summaries,
        suppliers=net_snap.suppliers,
        supplier_deliveries=net_snap.supplier_deliveries,
        supplier_shares=net_snap.supplier_shares,
        inbound_shipments=net_snap.inbound_shipments,
        procurement_summaries=net_snap.procurement_summaries,
        route_disruption_observations=net_snap.route_disruption_observations,
        expiry_observations=net_snap.expiry_observations,
        digital_twin_results=(dt_res,),
        network_report=net_rep,
        config=cfg,
    )
    index = build_report_aggregation_index(snap)

    print(
        f"Network: {len(snap.facilities)} facilities x {len(snap.medicines)} medicines "
        f"({len(snap.forecasts)} forecasts, {len(snap.batches)} batches)"
    )
    _, s_snap = _bench_stats(_build_snap)
    print(f"1. Report snapshot validation & fingerprint: {s_snap}")
    fac_rep, s_fac = _bench_stats(
        lambda: build_facility_performance_report(snap, index, rf, cfg, pg)
    )
    med_rep, s_med = _bench_stats(lambda: build_medicine_performance_report(snap, index, rf, pg))
    stk_rep, s_stk = _bench_stats(lambda: build_stockout_expiry_report(snap, index, rf, pg))
    red_rep, s_red = _bench_stats(
        lambda: build_redistribution_performance_report(snap, index, rf, pg)
    )
    prc_rep, s_prc = _bench_stats(lambda: build_procurement_performance_report(snap, index, rf, pg))
    sup_rep, s_sup = _bench_stats(lambda: build_supplier_performance_report(snap, index, rf, pg))
    _, s_scn = _bench_stats(lambda: build_scenario_operational_report(snap, rf, pg))
    net_v_rep, s_net = _bench_stats(lambda: build_network_vulnerability_report(snap, rf, pg))
    gov_rep, s_gov = _bench_stats(lambda: build_governance_audit_report(snap, rf))
    dq_rep, s_dq = _bench_stats(lambda: build_data_quality_report(snap, index, rf, pg))
    exec_rep, s_exec = _bench_stats(
        lambda: build_executive_overview_report(
            snap,
            index,
            rf,
            stockout_expiry=stk_rep,
            redistribution=red_rep,
            procurement=prc_rep,
            supplier_rep=sup_rep,
            network_rep=net_v_rep,
            governance_rep=gov_rep,
        )
    )
    _ = build_executive_narrative(
        snapshot=snap,
        executive=exec_rep,
        facility_report=fac_rep,
        medicine_report=med_rep,
        stockout_expiry=stk_rep,
        redistribution=red_rep,
        procurement=prc_rep,
        network_report=net_v_rep,
        data_quality=dq_rep,
    )

    print(f"2. Executive report generation: {s_exec}")
    print(f"3. Facility report generation: {s_fac}")
    print(f"4. Medicine report generation: {s_med}")
    print(f"5. Stockout & expiry reporting: {s_stk}")
    print(f"6. Redistribution reporting: {s_red}")
    print(f"7. Procurement reporting: {s_prc}")
    print(f"8. Supplier reporting: {s_sup}")
    print(f"9. Scenario report generation: {s_scn}")
    print(f"10. Network vulnerability report: {s_net}")
    print(f"11. Governance report: {s_gov}")
    print(f"12. Data-quality report: {s_dq}")

    t_cold0 = time.perf_counter()
    full_cold = generate_operational_report(snap, config=cfg, pagination=pg)
    cold_ms = (time.perf_counter() - t_cold0) * 1000.0
    full_rep, s_full = _bench_stats(
        lambda: generate_operational_report(snap, config=cfg, pagination=pg)
    )
    kpis_cnt = len(full_cold.report_metrics)
    print(f"13a. Complete regional report [cold]: {cold_ms:.2f} ms (kpis={kpis_cnt})")
    print(f"13b. Complete regional report [1w+5r]: {s_full}")

    _, s_json = _bench_stats(lambda: export_report_json(full_rep))
    _, s_csv = _bench_stats(lambda: export_all_report_csvs(full_rep))
    _, s_pdf = _bench_stats(lambda: export_report_pdf(full_rep))
    print(f"14. JSON export: {s_json}")
    print(f"15. CSV export (all 10 tables): {s_csv}")
    print(f"16. Optional PDF adapter: {s_pdf}")


if __name__ == "__main__":
    main()
