import datetime

import pytest
from app.engine.digital_twin import (
    DeltaAssessment,
    DemandShockEvent,
    DigitalTwinValidationError,
    HypotheticalProcurementIntervention,
    HypotheticalTransferIntervention,
    MetricPolarity,
    SupplierDelayEvent,
    TransportDisruptionEvent,
    assess_metric_delta,
    build_scenario_comparison,
    compare_scenarios,
    compute_safe_percentage_delta,
    generate_candidate_transfer_interventions,
    run_scenario_simulation,
)
from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_full_engine_regional_snapshot,
    make_scenario,
    make_standard_two_facility_snapshot,
)


def test_metrics_comparison_zero_denominator_and_polarity_assessments() -> None:
    assert compute_safe_percentage_delta(0.0, 10.0) is None
    assert compute_safe_percentage_delta(100.0, 75.0) == -25.0
    assert (
        assess_metric_delta(
            baseline_value=10.0, scenario_value=5.0, polarity=MetricPolarity.LOWER_IS_BETTER
        )
        == DeltaAssessment.IMPROVED
    )
    assert (
        assess_metric_delta(
            baseline_value=5.0, scenario_value=10.0, polarity=MetricPolarity.LOWER_IS_BETTER
        )
        == DeltaAssessment.REGRESSED
    )
    assert (
        assess_metric_delta(
            baseline_value=5.0, scenario_value=10.0, polarity=MetricPolarity.HIGHER_IS_BETTER
        )
        == DeltaAssessment.IMPROVED
    )
    assert (
        assess_metric_delta(
            baseline_value=0.0, scenario_value=50.0, polarity=MetricPolarity.CONTEXTUAL
        )
        == DeltaAssessment.CONTEXTUAL_CHANGE
    )

    snap1 = make_standard_two_facility_snapshot(donor_qty=400, recv_qty=20)
    snap2 = make_standard_two_facility_snapshot(donor_qty=450, recv_qty=20)
    r1 = run_scenario_simulation(snap1, make_scenario(snap1, horizon_days=10))
    r2 = run_scenario_simulation(snap2, make_scenario(snap2, horizon_days=10))
    with pytest.raises(DigitalTwinValidationError):
        build_scenario_comparison(
            baseline_metrics=r1.baseline_metrics,
            scenario_metrics=r2.scenario_metrics,
            ordered_events=(),
            affected_facilities=(),
        )


def test_regional_winter_demand_surge_combined_scenario_ranking_and_explanations() -> None:
    snap = make_standard_two_facility_snapshot(
        donor_qty=400, recv_qty=20, include_inbound=True, donor_expiry_days=120
    )

    # Scenario A: Disruptions only ("Regional Winter Demand Surge")
    surge_events = (
        DemandShockEvent(
            event_id="WINTER-DEMAND",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            start_date=AS_OF,
            end_date=AS_OF + datetime.timedelta(days=13),
            demand_multiplier=1.3,
        ),
        SupplierDelayEvent(
            event_id="WINTER-SUP-DELAY",
            supplier_id="SUP-1",
            inbound_shipment_id="INB-CON-1",
            effective_date=AS_OF,
            additional_delay_days=5,
        ),
        TransportDisruptionEvent(
            event_id="WINTER-ROUTE-SLOW",
            transit_link_id="LNK-D-TO-R",
            start_date=AS_OF,
            end_date=AS_OF + datetime.timedelta(days=10),
            route_blocked=False,
            additional_transit_days=2,
            capacity_multiplier=1.0,
        ),
    )
    sc_surge_only = make_scenario(
        snap,
        scenario_id="SCEN-SURGE-ONLY",
        scenario_name="Regional Winter Demand Surge",
        description="Combined demand shock, supplier delay, and slower transit.",
        events=surge_events,
        horizon_days=14,
    )

    # Scenario B: Combined Surge + Hypothetical Transfer from Donor B->A
    xfer = HypotheticalTransferIntervention(
        intervention_id="WINTER-XFER",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=60,
        scheduled_dispatch_date=AS_OF,
    )
    sc_with_xfer = make_scenario(
        snap,
        scenario_id="SCEN-WITH-XFER",
        scenario_name="Winter Surge + Transfer",
        description="Combined surge mitigated with hypothetical donor transfer.",
        events=surge_events,
        interventions=(xfer,),
        horizon_days=14,
    )

    # Scenario C: Combined Surge + Hypothetical Transfer + Alternative Supplier PO
    proc = HypotheticalProcurementIntervention(
        intervention_id="WINTER-ALT-PO",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        quantity=80,
        assumed_order_date=AS_OF,
    )
    sc_with_both = make_scenario(
        snap,
        scenario_id="SCEN-WITH-BOTH",
        scenario_name="Winter Surge + Transfer + Alt PO",
        description="Combined surge mitigated with transfer and alternative supplier delivery.",
        events=surge_events,
        interventions=(xfer, proc),
        horizon_days=14,
    )

    multi = compare_scenarios(snap, (sc_surge_only, sc_with_xfer, sc_with_both))
    assert multi.best_scenario_id == "SCEN-WITH-BOTH"
    assert [r.scenario_id for r in multi.rankings] == [
        "SCEN-WITH-BOTH",
        "SCEN-WITH-XFER",
        "SCEN-SURGE-ONLY",
    ]

    best = [r for r in multi.results if r.provenance.scenario_id == "SCEN-WITH-BOTH"][0]
    exp = best.explanation
    assert exp.what_changed_from_baseline != ""
    assert len(exp.applied_events_summary) == 3
    assert "FAC-DONOR" in exp.affected_facilities
    assert "FAC-RECV" in exp.affected_facilities
    assert "MED-1" in exp.affected_medicines
    assert "multiplier=" not in exp.demand_change_summary  # prose summary
    assert len(exp.delivery_schedule_changes) == 1
    assert len(exp.route_changes_summary) == 1
    assert exp.days_of_cover_summary != ""
    assert len(exp.interventions_summary) == 2
    assert len(exp.limiting_assumptions) >= 3
    assert len(best.facility_timeline) == 14 * 2
    assert len(best.medicine_timeline) == 14
    assert len(best.event_ledger) > 0


def test_full_six_facility_network_integration_and_candidate_generation() -> None:
    snap = make_full_engine_regional_snapshot(
        n_facilities=3, n_medicines=4, history_days=30, horizon_days=20
    )
    candidates = generate_candidate_transfer_interventions(snap)
    assert isinstance(candidates, tuple)
    res = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            scenario_id="NET-CAND",
            interventions=candidates[:3],
            horizon_days=14,
        ),
    )
    assert res.scenario_metrics.facilities_analysed == 3
    assert res.scenario_metrics.medicines_analysed == 4

    with pytest.raises(DigitalTwinValidationError):
        compare_scenarios(snap, ())
