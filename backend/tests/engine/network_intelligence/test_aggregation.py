import datetime

from app.engine.network_intelligence import (
    NetworkAnalysisConfig,
    SanitisedWorkflowEvent,
    analyze_network_bottlenecks,
    build_snapshot_aggregation_index,
)
from app.engine.redistribution.domain import (
    RedistributionSummary,
    RejectedCandidate,
    RejectionReason,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot


def test_aggregation_deduplicates_rejections_and_filters_to_window() -> None:
    snap = make_two_facility_network_snapshot(obs_days=90, stockout_offsets=(1, 2, 3))
    dup_candidate = RejectedCandidate(
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR",
        link_id="LNK-D-R",
        rejection_reason=RejectionReason.BELOW_SAFETY_STOCK,
        detail="Duplicate rejection",
    )
    rs1 = RedistributionSummary(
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
        unresolved_shortage_units=40,
        rejection_reason_counts={RejectionReason.BELOW_SAFETY_STOCK: 1},
        receiver_assessments=(),
        donor_assessments=(),
        proposals=(),
        rejected_candidates=(dup_candidate,),
    )
    # Second identical summary should not inflate unique rejection count
    out_of_window_wf = SanitisedWorkflowEvent(
        event_id="WF-OLD",
        workflow_id="WF-OLD",
        recommendation_type="TRANSFER",
        facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        action="TRANSFER_REJECTED",
        previous_status="PROPOSED",
        new_status="REJECTED",
        rejection_category="STOCK_CHANGED",
        event_date=AS_OF - datetime.timedelta(days=120),
    )
    snap2 = snap.model_copy(
        update={
            "redistribution_summaries": (rs1, rs1),
            "workflow_events": (out_of_window_wf,),
        }
    )
    cfg = NetworkAnalysisConfig()
    idx = build_snapshot_aggregation_index(snapshot=snap2, config=cfg)
    assert len(idx.unique_rejected_candidates) == 1
    assert len(idx.workflow_events_in_window) == 0
    report = analyze_network_bottlenecks(snap2, cfg)
    assert report.unresolved_shortage_summary.redistribution_unresolved_shortage_units == 80
