from app.engine.reporting import build_report_aggregation_index

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_aggregation_index_builds_readonly_sorted_deduplicated_lookups() -> None:
    snap = make_full_reporting_snapshot(include_second_medicine=True)
    # Duplicate redistribution summary should deduplicate identical proposal_id
    dup_snap = snap.model_copy(
        update={"redistribution_summaries": snap.redistribution_summaries * 2}
    )
    idx = build_report_aggregation_index(dup_snap)

    assert sorted(idx.facility_by_id) == ["FAC-DONOR", "FAC-RECV"]
    assert idx.unit_by_medicine == {"MED-1": "tablets", "MED-2": "vials"}
    assert len(idx.dedup_proposals) == len(snap.redistribution_summaries[0].proposals)
    assert len(idx.procurement_suggestions) == len(snap.procurement_summaries[0].suggestions)
    assert "SUP-1" in idx.deliveries_by_supplier
    assert "MED-1" in idx.shares_by_medicine
    assert "WF-TRF-1" in idx.workflows_by_id
