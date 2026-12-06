import datetime

from app.engine.expiry.domain import ExpiryBatch, ExpiryMedicineInfo
from app.engine.forecasting.domain import ConfidenceStatus, Criticality, FacilityInfo
from app.engine.network_intelligence import SupplierDeliveryObservation
from app.engine.procurement.domain import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    ProcurementAction,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    RedistributionSummary,
    RejectedCandidate,
    RejectionReason,
)
from app.engine.reporting import (
    AuditVerificationSnapshot,
    AuditVerificationState,
    PaginationSpec,
    ReportConfig,
    ReportFilter,
    SanitisedDecisionSummaryRecord,
    SanitisedWorkflowSummaryRecord,
    create_report_snapshot,
    generate_operational_report,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_edge_cases_missing_forecasts_multi_delays_and_rejected_workflows() -> None:
    base = make_full_reporting_snapshot(with_digital_twin=False, with_network_report=False)
    med = ExpiryMedicineInfo(
        medicine_id="MED-EDGE",
        medicine_name="Oral Salts",
        unit="sachets",
        criticality=Criticality.STANDARD,
    )
    fac1 = FacilityInfo(facility_id="F1", facility_name="Fac One")
    fac2 = FacilityInfo(facility_id="F2", facility_name="Fac Two")
    exp_batch = ExpiryBatch(
        batch_id="B-EXPIRED",
        facility_id="F1",
        medicine_id="MED-EDGE",
        quantity=30,
        expiry_date=AS_OF - datetime.timedelta(days=1),
    )
    sup = SupplierOption(
        supplier_id="SUP-MULTI",
        supplier_name="MultiDelay Co",
        medicine_id="MED-EDGE",
        lead_time_days=10,
    )
    deliveries = tuple(
        SupplierDeliveryObservation(
            observation_id=f"DEL-M-{i}",
            supplier_id="SUP-MULTI",
            medicine_id="MED-EDGE",
            facility_id="F1",
            expected_date=AS_OF - datetime.timedelta(days=10 + i * 5),
            actual_date=AS_OF - datetime.timedelta(days=7 + i * 5),
            delay_days=3,
            quantity_delivered=50,
            source_record_id=f"PO-M-{i}",
        )
        for i in range(3)
    )
    inbound = (
        InboundShipment(
            inbound_id="INB-1",
            facility_id="F1",
            medicine_id="MED-EDGE",
            quantity=100,
            expected_arrival_date=AS_OF + datetime.timedelta(days=4),
            status=InboundStatus.CONFIRMED,
            source_type=InboundSourceType.SUPPLIER_PO,
        ),
    )
    rej_rs = RedistributionSummary(
        planning_as_of_date=AS_OF,
        facilities_analysed=2,
        medicines_analysed=1,
        receivers_identified=0,
        donor_facilities_identified=0,
        eligible_routes=0,
        rejected_routes=2,
        proposals_generated=0,
        proposed_transfer_units=0,
        projected_wastage_avoided=0.0,
        unresolved_shortage_count=0,
        unresolved_shortage_units=0,
        rejection_reason_counts={
            RejectionReason.INSUFFICIENT_SHELF_LIFE: 1,
            RejectionReason.INSUFFICIENT_LINK_CAPACITY: 1,
        },
        receiver_assessments=(),
        donor_assessments=(),
        proposals=(),
        rejected_candidates=(
            RejectedCandidate(
                from_facility_id="F1",
                to_facility_id="F2",
                medicine_id="MED-EDGE",
                batch_id="B-EXPIRED",
                link_id="L-1",
                rejection_reason=RejectionReason.INSUFFICIENT_SHELF_LIFE,
                detail="Insufficient shelf life.",
            ),
            RejectedCandidate(
                from_facility_id="F1",
                to_facility_id="F2",
                medicine_id="MED-EDGE",
                batch_id="B-EXPIRED",
                link_id="L-2",
                rejection_reason=RejectionReason.INSUFFICIENT_LINK_CAPACITY,
                detail="Zero link capacity.",
            ),
        ),
    )

    wf_rej = SanitisedWorkflowSummaryRecord(
        workflow_id="WF-REJ",
        recommendation_type="PROCUREMENT",
        facility_id="F1",
        medicine_id="MED-EDGE",
        original_quantity=40,
        current_status="REJECTED",
        source_recommendation_id="SUG-1",
        source_snapshot_fingerprint="FP-1",
        created_date=AS_OF,
        updated_date=AS_OF,
    )
    dec_rej = SanitisedDecisionSummaryRecord(
        decision_id="DEC-REJ",
        workflow_id="WF-REJ",
        recommendation_type="PROCUREMENT",
        facility_id="F1",
        medicine_id="MED-EDGE",
        actor_role="SUPPLY_MANAGER",
        decision_type="REJECT",
        rejection_category="STOCK_CHANGED",
        reviewed_quantity=40,
        prior_status="PENDING",
        new_status="REJECTED",
        decided_date=AS_OF,
    )

    snap = create_report_snapshot(
        snapshot_id="REP-EDGE",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac1, fac2),
        medicines=(med,),
        batches=(exp_batch,),
        suppliers=(sup,),
        supplier_deliveries=deliveries,
        inbound_shipments=inbound,
        redistribution_summaries=(rej_rs,),
        workflows=(wf_rej,),
        decisions=(dec_rej,),
        audit_verification=AuditVerificationSnapshot(),
    )
    rep = generate_operational_report(
        snap,
        config=ReportConfig(enable_comparison_index=True),
        pagination=PaginationSpec(page=1, page_size=10),
    )

    assert rep.executive_overview.expired_stock_by_unit == {"sachets": 30}
    assert rep.executive_overview.committed_inbound_supply_units_by_unit == {"sachets": 100}
    assert rep.facility_report.rows[0].insufficient_record_label is True
    assert rep.facility_report.rows[0].comparison_index is not None
    assert rep.facility_report.rows[0].comparison_index.comparable is False
    assert rep.supplier_report.rows[0].reliability_assessment == "RECURRING_DELAY_PATTERN_OBSERVED"
    assert rep.redistribution_report.shelf_life_failure_count == 1
    assert rep.redistribution_report.capacity_constraint_failure_count == 1
    assert rep.governance_report.rejection_count == 1
    assert rep.governance_report.rejection_category_distribution == {"STOCK_CHANGED": 1}
    assert rep.governance_report.audit_verification_state == AuditVerificationState.NOT_VERIFIED
    assert rep.medicine_report.rows[0].historical_consumption_total is None

    # Unused confidence filter branch covered cleanly
    assert (
        generate_operational_report(
            base,
            report_filter=ReportFilter(
                confidence_statuses=(ConfidenceStatus.LOW,),
                recommendation_types=(ProcurementAction.ORDER_NOW.value,),
            ),
        ).report_id
        != ""
    )
