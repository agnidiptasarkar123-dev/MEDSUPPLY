from app.engine.reporting import (
    EpistemicClassification,
    SanitisedWorkflowSummaryRecord,
    create_report_snapshot,
    generate_operational_report,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_redistribution_report_separates_proposed_approved_and_completed() -> None:
    base = make_full_reporting_snapshot()
    prop = base.redistribution_summaries[0].proposals[0]

    # Mark proposal workflow as COMPLETED in Module 06
    wf_comp = SanitisedWorkflowSummaryRecord(
        workflow_id="WF-COMP-1",
        recommendation_type="TRANSFER",
        facility_id=prop.from_facility_id,
        to_facility_id=prop.to_facility_id,
        medicine_id=prop.medicine_id,
        batch_id=prop.batch_id,
        original_quantity=prop.quantity,
        current_status="COMPLETED",
        source_recommendation_id=prop.proposal_id,
        source_snapshot_fingerprint="FP-COMP",
        created_date=AS_OF,
        updated_date=AS_OF,
    )
    snap_comp = create_report_snapshot(
        snapshot_id="REP-REDIST-COMP",
        as_of_date=AS_OF,
        reporting_period_start=base.metadata.reporting_period_start,
        reporting_period_end=AS_OF,
        facilities=base.facilities,
        medicines=base.medicines,
        forecasts=base.forecasts,
        batches=base.batches,
        expiry_summaries=base.expiry_summaries,
        redistribution_summaries=base.redistribution_summaries,
        workflows=(wf_comp,),
    )
    rep_prop = generate_operational_report(base)
    rep_comp = generate_operational_report(snap_comp)

    assert (
        rep_prop.redistribution_report.pending_review_quantities_by_unit["tablets"] == prop.quantity
    )
    assert rep_prop.redistribution_report.completed_simulated_quantities_by_unit == {}
    assert (
        rep_prop.redistribution_report.rows[0].quantity_epistemic
        == EpistemicClassification.PROPOSED
    )
    assert (
        rep_prop.redistribution_report.rows[0].wastage_avoidance_epistemic
        == EpistemicClassification.HYPOTHETICAL
    )

    assert (
        rep_comp.redistribution_report.completed_simulated_quantities_by_unit["tablets"]
        == prop.quantity
    )
    assert (
        rep_comp.redistribution_report.rows[0].quantity_epistemic
        == EpistemicClassification.CONFIRMED
    )

    # Exercise APPROVED, IN_TRANSIT, REJECTED, and filter branches
    for status_name in ("APPROVED", "IN_TRANSIT", "REJECTED"):
        wf_state = wf_comp.model_copy(update={"current_status": status_name})
        snap_st = create_report_snapshot(
            snapshot_id=f"REP-REDIST-{status_name}",
            as_of_date=AS_OF,
            reporting_period_start=base.metadata.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            forecasts=base.forecasts,
            batches=base.batches,
            expiry_summaries=base.expiry_summaries,
            redistribution_summaries=base.redistribution_summaries,
            workflows=(wf_state,),
        )
        rep_st = generate_operational_report(snap_st)
        rr = rep_st.redistribution_report
        assert rr.rows[0].workflow_status == status_name
        if status_name == "APPROVED":
            assert rr.approved_quantities_by_unit["tablets"] == prop.quantity
        elif status_name == "IN_TRANSIT":
            assert rr.in_transit_quantities_by_unit["tablets"] == prop.quantity
        else:
            assert rr.rejected_quantities_by_unit["tablets"] == prop.quantity

    from app.engine.reporting import ReportFilter

    filtered_none = generate_operational_report(
        snap_comp,
        report_filter=ReportFilter(workflow_statuses=("IN_TRANSIT",)),
    )
    assert filtered_none.redistribution_report.rows == ()

    filtered_fac = generate_operational_report(
        snap_comp,
        report_filter=ReportFilter(facility_ids=("FAC-NONE",)),
    )
    assert filtered_fac.redistribution_report.rows == ()

    # Duplicate proposal donor pair shares donor_protected_reserve once
    p2 = prop.model_copy(update={"proposal_id": f"{prop.proposal_id}-B", "quantity": 10})
    rs_two = base.redistribution_summaries[0].model_copy(update={"proposals": (prop, p2)})
    snap_two = create_report_snapshot(
        snapshot_id="REP-REDIST-TWO",
        as_of_date=AS_OF,
        reporting_period_start=base.metadata.reporting_period_start,
        reporting_period_end=AS_OF,
        facilities=base.facilities,
        medicines=base.medicines,
        forecasts=base.forecasts,
        batches=base.batches,
        expiry_summaries=base.expiry_summaries,
        redistribution_summaries=(rs_two,),
    )
    rep_two = generate_operational_report(snap_two)
    assert rep_two.redistribution_report.total_generated_proposals == 2
