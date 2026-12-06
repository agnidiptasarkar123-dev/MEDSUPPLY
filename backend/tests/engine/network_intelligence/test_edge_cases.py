import datetime

import pytest
from app.engine.digital_twin import (
    DemandShockEvent,
    create_digital_twin_snapshot,
    run_scenario_simulation,
)
from app.engine.expiry.domain import ExpiryMedicineInfo
from app.engine.forecasting.domain import Criticality
from app.engine.network_intelligence import (
    FindingType,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    NetworkIntelligenceReport,
    RouteDisruptionObservation,
    SanitisedWorkflowEvent,
    SupplierSupplyShareRecord,
    analyze_network_bottlenecks,
    compare_network_reports,
    create_network_analysis_snapshot,
)
from app.engine.procurement.domain import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    PostArrivalExpiryRisk,
    ProcurementAction,
    ProcurementNetworkSummary,
    ProcurementReasoningTrace,
    ProcurementSuggestion,
    ProcurementTraceCalculations,
    ProcurementTraceInbound,
    ProcurementTraceInputs,
    ScenarioComparison,
)
from app.engine.redistribution.domain import RedistributionFacility

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_scenario,
    make_standard_two_facility_snapshot,
)
from tests.engine.network_intelligence.helpers import (
    make_metadata,
    make_two_facility_network_snapshot,
)


def test_edge_cases_missing_provenance_empty_snapshot_and_systemic_scenario_chain() -> None:
    # 1. Missing supplier + minimal 1-facility 1-medicine snapshot without observations
    fac = RedistributionFacility(facility_id="FAC-SOLO", facility_name="Solo Facility")
    med = ExpiryMedicineInfo(
        medicine_id="MED-SOLO",
        medicine_name="Insulin",
        unit="vials",
        criticality=Criticality.ESSENTIAL,
    )
    minimal = create_network_analysis_snapshot(
        NetworkAnalysisSnapshot(
            metadata=make_metadata(snapshot_id="MINIMAL", source_fingerprints={}),
            facilities=(fac,),
            medicines=(med,),
        )
    )
    rpt_min = analyze_network_bottlenecks(minimal, NetworkAnalysisConfig())
    assert rpt_min.transportation_vulnerability_summary.average_shortest_path_days is None
    assert "FAC-SOLO" in rpt_min.network_dependency_summary.isolated_facility_ids
    assert any(
        f.finding_type == FindingType.INSUFFICIENT_SUPPLIER_HISTORY for f in rpt_min.findings
    )

    # 2. Digital Twin comparison escalation vs improvement + procurement gap recurrence
    base_snap = make_two_facility_network_snapshot(stockout_offsets=(1, 4, 8), obs_days=90)
    sug = ProcurementSuggestion(
        suggestion_id="SUG-GAP-1",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        as_of_date=AS_OF,
        lead_time_days=5,
        expected_arrival_date=AS_OF + datetime.timedelta(days=5),
        suggested_order_date=AS_OF,
        latest_feasible_order_date=AS_OF,
        usable_stock=20,
        lead_time_demand=50.0,
        safety_stock=15,
        reorder_point=65.0,
        inventory_position=20,
        target_cover_demand=140.0,
        projected_stock_at_receipt=0.0,
        raw_order_quantity=120.0,
        final_order_quantity=120,
        minimum_order_quantity=20,
        order_multiple=10,
        maximum_order_quantity=1000,
        uncovered_quantity=30.0,
        stockout_before_arrival=True,
        uncovered_demand_before_arrival=30.0,
        post_arrival_expiry_risk=PostArrivalExpiryRisk.LOW,
        scenarios=ScenarioComparison(
            baseline_order_quantity=120,
            committed_order_quantity=120,
            conditional_order_quantity=120,
            approved_transfer_inbound=0,
            confirmed_supplier_inbound=0,
            pending_proposed_transfer_inbound=0,
        ),
        procurement_action=ProcurementAction.EMERGENCY_REVIEW_REQUIRED,
        confidence_status=base_snap.forecasts[1].confidence_status,
        reasoning_trace=ProcurementReasoningTrace(
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            supplier_id="SUP-1",
            inputs=ProcurementTraceInputs(
                usable_stock=20, supplier_lead_time_days=5, target_cover_days=14
            ),
            calculations=ProcurementTraceCalculations(
                lead_time_demand=50.0,
                safety_stock=15,
                reorder_point=65.0,
                target_cover_demand=140.0,
                projected_stock_at_arrival=0.0,
                raw_order_quantity=120.0,
                final_order_quantity=120,
            ),
            inbound=ProcurementTraceInbound(
                confirmed_inbound=0, approved_transfer_inbound=0, proposed_transfer_inbound=0
            ),
            scenarios=ScenarioComparison(
                baseline_order_quantity=120,
                committed_order_quantity=120,
                conditional_order_quantity=120,
                approved_transfer_inbound=0,
                confirmed_supplier_inbound=0,
                pending_proposed_transfer_inbound=0,
            ),
            decision=ProcurementAction.EMERGENCY_REVIEW_REQUIRED,
            demand_window_explanation="50u",
            safety_stock_explanation="15u",
            reorder_and_position_explanation="65 vs 20",
            fefo_projection_explanation="0u",
            order_rounding_explanation="120u",
            supplier_constraints_explanation="SUP-1",
            data_quality_warnings=(),
        ),
        rejected_alternatives=(),
    )
    proc_sum = ProcurementNetworkSummary(
        planning_as_of_date=AS_OF,
        facilities_analysed=2,
        medicines_analysed=1,
        reorder_alert_count=1,
        emergency_review_count=1,
        total_committed_order_units=120,
        total_conditional_order_units=120,
        unresolved_shortage_count=1,
        data_review_required_count=0,
        suggestions=(sug,),
    )
    snap_gap = base_snap.model_copy(
        update={
            "procurement_summaries": (proc_sum,),
            "inbound_shipments": (
                InboundShipment(
                    inbound_id="INB-1",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    quantity=10,
                    expected_arrival_date=AS_OF + datetime.timedelta(days=3),
                    status=InboundStatus.CONFIRMED,
                    source_type=InboundSourceType.SUPPLIER_PO,
                ),
            ),
        }
    )
    rpt_gap = analyze_network_bottlenecks(snap_gap, NetworkAnalysisConfig())
    assert any(f.finding_type == FindingType.REPEATED_REPLENISHMENT_GAP for f in rpt_gap.findings)

    # Multi-report reconciliation invariant guard rejects manually tampered report
    raw_rpt = rpt_gap.model_dump()
    with pytest.raises(ValueError, match="reconcile"):
        NetworkIntelligenceReport.model_validate(
            {**raw_rpt, "critical_findings": rpt_gap.critical_findings + 1}
        )
    with pytest.raises(ValueError, match="affected_facilities"):
        NetworkIntelligenceReport.model_validate({**raw_rpt, "affected_facilities": ()})

    # Digital Twin result snapshot mismatch validation
    dt_base = make_standard_two_facility_snapshot()
    dt_res = run_scenario_simulation(
        dt_base,
        make_scenario(
            dt_base,
            scenario_id="SC-MISMATCH",
            events=(
                DemandShockEvent(
                    event_id="DS-M",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    start_date=AS_OF,
                    end_date=AS_OF,
                    demand_multiplier=1.5,
                ),
            ),
        ),
    )
    dt_other = create_digital_twin_snapshot(
        snapshot_id=dt_base.metadata.snapshot_id,
        as_of_date=AS_OF,
        source_version="2.0-different",
        simulator_seed=99,
        facilities=dt_base.facilities,
        medicines=dt_base.medicines,
        batches=dt_base.batches,
        forecasts=dt_base.forecasts,
    )
    with pytest.raises(ValueError, match="snapshot_fingerprint"):
        NetworkAnalysisSnapshot(
            metadata=make_metadata(),
            facilities=base_snap.facilities,
            medicines=base_snap.medicines,
            digital_twin_snapshots=(dt_other,),
            digital_twin_results=(dt_res,),
        )

    # Unknown workflow previous_status rejected
    with pytest.raises(ValueError, match="previous_status"):
        SanitisedWorkflowEvent(
            event_id="EV-BAD-PREV",
            workflow_id="WF-1",
            recommendation_type="TRANSFER",
            facility_id="FAC-DONOR",
            medicine_id="MED-1",
            action="TRANSFER_APPROVED",
            previous_status="BOGUS_PREV",
            new_status="APPROVED",
            event_date=AS_OF,
        )

    # Report comparison escalation & improvement on single-facility shortage toggle
    snap_less = make_two_facility_network_snapshot(stockout_offsets=(1, 2), obs_days=90)
    snap_more = make_two_facility_network_snapshot(stockout_offsets=(1, 2, 3, 4, 5), obs_days=90)
    r_less = analyze_network_bottlenecks(snap_less, NetworkAnalysisConfig())
    r_more = analyze_network_bottlenecks(snap_more, NetworkAnalysisConfig())
    cmp_inc = compare_network_reports(r_less, r_more)
    assert len(cmp_inc.severity_escalations) >= 1
    cmp_dec = compare_network_reports(r_more, r_less)
    assert len(cmp_dec.severity_improvements) >= 1

    # Duplicate share per (supplier, medicine) & out-of-range route disruption rejected
    with pytest.raises(ValueError, match="Duplicate supplier share"):
        sh = SupplierSupplyShareRecord(
            share_id="SH-A",
            supplier_id="SUP-1",
            medicine_id="MED-1",
            supply_share=0.5,
            total_units_supplied=50,
            observation_start_date=AS_OF - datetime.timedelta(days=5),
            observation_end_date=AS_OF,
            source_record_id="SRC-A",
        )
        NetworkAnalysisSnapshot(
            metadata=base_snap.metadata,
            facilities=base_snap.facilities,
            medicines=base_snap.medicines,
            suppliers=base_snap.suppliers,
            supplier_shares=(sh, sh.model_copy(update={"share_id": "SH-B"})),
        )
    with pytest.raises(ValueError, match="as_of_date"):
        NetworkAnalysisSnapshot(
            metadata=base_snap.metadata,
            facilities=base_snap.facilities,
            medicines=base_snap.medicines,
            transit_links=base_snap.transit_links,
            route_disruption_observations=(
                RouteDisruptionObservation(
                    observation_id="RO-FUT",
                    transit_link_id="LNK-D-R",
                    disruption_date=AS_OF + datetime.timedelta(days=1),
                    effective_capacity_units=10,
                    source_record_id="SRC-FUT",
                ),
            ),
        )
