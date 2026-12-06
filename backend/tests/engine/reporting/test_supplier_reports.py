import datetime

from app.engine.network_intelligence import SupplierDeliveryObservation
from app.engine.reporting import ReportFilter, create_report_snapshot, generate_operational_report

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_supplier_report_does_not_mark_single_delay_unreliable() -> None:
    snap = make_full_reporting_snapshot(include_second_medicine=True, with_digital_twin=True)
    rep = generate_operational_report(snap)
    sr = rep.supplier_report
    assert sr.suppliers_represented == 2
    by_id = {r.supplier_id: r for r in sr.rows}
    row = by_id["SUP-1"]
    assert row.supplier_id == "SUP-1"
    assert row.recorded_delivery_count == 1
    assert row.recorded_delay_count == 1
    assert row.reliability_assessment == "SINGLE_DELAY_OBSERVED_NOT_UNRELIABLE"
    assert row.contractual_lead_time_by_medicine == {"MED-1": 5}
    assert row.hypothetical_digital_twin_delay_days >= 1
    assert row.hhi_by_medicine == {"MED-1": 1.0}

    row2 = by_id["SUP-2"]
    assert row2.missing_delivery_history is True
    assert row2.reliability_assessment == "INSUFFICIENT_DELIVERY_HISTORY"

    # Medicine filter and supplier_ids filter skipping unrelated suppliers
    m2_only = generate_operational_report(snap, report_filter=ReportFilter(medicine_ids=("MED-2",)))
    assert [r.supplier_id for r in m2_only.supplier_report.rows] == ["SUP-2"]
    sup1_only = generate_operational_report(
        snap, report_filter=ReportFilter(supplier_ids=("SUP-1",))
    )
    assert [r.supplier_id for r in sup1_only.supplier_report.rows] == ["SUP-1"]

    # On-time delivery history -> NO_RECURRING_DELAY_PATTERN
    ontime = SupplierDeliveryObservation(
        observation_id="DEL-ONTIME",
        supplier_id="SUP-1",
        medicine_id="MED-1",
        facility_id="FAC-RECV",
        expected_date=snap.metadata.as_of_date - datetime.timedelta(days=5),
        actual_date=snap.metadata.as_of_date - datetime.timedelta(days=5),
        delay_days=0,
        quantity_delivered=50,
        source_record_id="PO-OT",
    )
    snap_ot = create_report_snapshot(
        snapshot_id="REP-SUP-OT",
        as_of_date=snap.metadata.as_of_date,
        reporting_period_start=snap.metadata.reporting_period_start,
        reporting_period_end=snap.metadata.reporting_period_end,
        facilities=snap.facilities,
        medicines=snap.medicines,
        suppliers=snap.suppliers,
        supplier_deliveries=(ontime,),
    )
    rep_ot = generate_operational_report(snap_ot)
    assert rep_ot.supplier_report.rows[0].reliability_assessment == "NO_RECURRING_DELAY_PATTERN"
