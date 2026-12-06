import csv
import io

from app.engine.forecasting.domain import FacilityInfo
from app.engine.reporting import (
    CsvTableType,
    create_report_snapshot,
    export_all_report_csvs,
    generate_operational_report,
    sanitize_csv_cell,
)

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_csv_exports_all_ten_tables_prevent_formula_injection_and_keep_negatives() -> None:
    # Formula prefixes escaped while negative numbers preserved cleanly
    assert sanitize_csv_cell("=CMD|'/C calc'!A0") == "'=CMD|'/C calc'!A0"
    assert sanitize_csv_cell("+SUM(1,2)") == "'+SUM(1,2)"
    assert sanitize_csv_cell("-2+3") == "'-2+3"
    assert sanitize_csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert sanitize_csv_cell("\t=1") == "'\t=1"
    assert sanitize_csv_cell("\r+1") == "'\r+1"
    assert sanitize_csv_cell("  =HYPERLINK()") == "'  =HYPERLINK()"
    assert sanitize_csv_cell(-42) == "-42"
    assert sanitize_csv_cell(-3.14) == "-3.14"
    assert sanitize_csv_cell(True) == "true"
    assert sanitize_csv_cell(None) == ""

    base = make_full_reporting_snapshot(with_digital_twin=True, with_network_report=True)
    inj_fac = FacilityInfo(facility_id="FAC-DONOR", facility_name="=EVIL_FAC")
    snap = create_report_snapshot(
        snapshot_id="REP-CSV-1",
        as_of_date=base.metadata.as_of_date,
        reporting_period_start=base.metadata.reporting_period_start,
        reporting_period_end=base.metadata.reporting_period_end,
        facilities=(inj_fac, base.facilities[1]),
        medicines=base.medicines,
        forecasts=base.forecasts,
        batches=base.batches,
        expiry_summaries=base.expiry_summaries,
        redistribution_summaries=base.redistribution_summaries,
        procurement_summaries=base.procurement_summaries,
        suppliers=base.suppliers,
        supplier_deliveries=base.supplier_deliveries,
        supplier_shares=base.supplier_shares,
        network_report=base.network_report,
    )
    rep = generate_operational_report(snap)
    artifacts = export_all_report_csvs(rep)
    assert set(artifacts) == set(CsvTableType)

    fac_csv = artifacts[CsvTableType.FACILITY].content_utf8
    rows = list(csv.reader(io.StringIO(fac_csv)))
    assert rows[0][0] == "facility_id"
    assert rows[1][1] == "'=EVIL_FAC"
