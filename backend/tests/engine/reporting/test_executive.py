import datetime

from app.engine.expiry.domain import ExpiryBatch
from app.engine.procurement.domain import InboundShipment, InboundSourceType, InboundStatus
from app.engine.reporting import (
    AuditVerificationState,
    ReportFilter,
    create_report_snapshot,
    generate_operational_report,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_executive_overview_reconciles_units_and_narrative_without_fabrications() -> None:
    snap = make_full_reporting_snapshot(include_second_medicine=True, multi_unit=True)
    report = generate_operational_report(snap)
    eo = report.executive_overview

    # Unit separation: tablets & vials kept strictly separate
    assert eo.usable_stock_by_unit == {"tablets": 680, "vials": 55}
    assert eo.facilities_analysed == 2
    assert eo.medicines_tracked == 2
    assert eo.audit_verification_state == AuditVerificationState.NOT_VERIFIED
    assert eo.proposals_generated == report.redistribution_report.total_generated_proposals
    assert eo.emergency_procurement_review_count == report.procurement_report.emergency_review_count

    # Executive narrative covers all 9 mandatory questions cleanly with provenance links
    nar = report.executive_narrative
    assert [s.question_number for s in nar.sections] == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    for s in nar.sections:
        assert s.generation_method == "DETERMINISTIC"
        assert len(s.source_references) >= 1
        assert "overall performance improved" not in s.answer.lower()

    # Batch-only usable/expired inventory fallback & filtered inbound shipment skipping
    b_usable = ExpiryBatch(
        batch_id="B-USE-E",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        quantity=45,
        expiry_date=AS_OF + datetime.timedelta(days=20),
    )
    b_other = ExpiryBatch(
        batch_id="B-OTH-E",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        quantity=12,
        expiry_date=AS_OF + datetime.timedelta(days=20),
    )
    inb_other = InboundShipment(
        inbound_id="INB-EXEC-OTH",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        quantity=80,
        expected_arrival_date=AS_OF + datetime.timedelta(days=3),
        status=InboundStatus.CONFIRMED,
        source_type=InboundSourceType.SUPPLIER_PO,
    )
    snap_batches_only = create_report_snapshot(
        snapshot_id="REP-EXEC-B",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=(b_usable, b_other),
        inbound_shipments=(inb_other,),
    )
    rep_b = generate_operational_report(
        snap_batches_only, report_filter=ReportFilter(facility_ids=("FAC-DONOR",))
    )
    assert rep_b.executive_overview.usable_stock_by_unit == {"tablets": 45}
    assert rep_b.executive_overview.committed_inbound_supply_units_by_unit == {}
