from app.engine.network_intelligence import (
    FindingType,
    NetworkAnalysisConfig,
    analyze_network_bottlenecks,
)
from app.engine.redistribution.domain import (
    RedistributionSummary,
    RejectedCandidate,
    RejectionReason,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot


def test_redistribution_rejections_grouped_and_link_capacity_bottleneck_detected() -> None:
    snap = make_two_facility_network_snapshot()
    cfg = NetworkAnalysisConfig()

    rejs = (
        RejectedCandidate(
            from_facility_id="FAC-DONOR",
            to_facility_id="FAC-RECV",
            medicine_id="MED-1",
            batch_id="B-DONOR",
            link_id="LNK-D-R",
            rejection_reason=RejectionReason.INSUFFICIENT_LINK_CAPACITY,
            detail="Link max_units too low.",
        ),
        RejectedCandidate(
            from_facility_id="FAC-DONOR",
            to_facility_id="FAC-RECV",
            medicine_id="MED-1",
            batch_id="B-DONOR",
            link_id="LNK-D-R",
            rejection_reason=RejectionReason.BELOW_SAFETY_STOCK,
            detail="Donor safety constraint.",
        ),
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
        unresolved_shortage_units=50,
        rejection_reason_counts={
            RejectionReason.INSUFFICIENT_LINK_CAPACITY: 1,
            RejectionReason.BELOW_SAFETY_STOCK: 1,
        },
        receiver_assessments=(),
        donor_assessments=(),
        proposals=(),
        rejected_candidates=rejs,
    )
    snap2 = snap.model_copy(update={"redistribution_summaries": (rs,)})
    rpt = analyze_network_bottlenecks(snap2, cfg)

    redist_f = [
        f for f in rpt.findings if f.finding_type == FindingType.REDISTRIBUTION_FAILURE_PATTERN
    ]
    assert len(redist_f) == 1
    assert redist_f[0].raw_metrics["unique_candidate_rejections"] == 2
    assert any(f.finding_type == FindingType.LINK_CAPACITY_BOTTLENECK for f in rpt.findings)
