import csv
import datetime
import io
from collections.abc import Sequence

from app.engine.reporting.constants import (
    CSV_DANGEROUS_PREFIX_CHARS,
    CSV_FORMULA_PREFIX,
    CsvTableType,
)
from app.engine.reporting.domain import CsvExportArtifact, RegionalOperationalReport
from app.engine.reporting.validation import verify_no_sensitive_value


def sanitize_csv_cell(value: object, *, field_name: str = "csv_cell") -> str:
    """Safely encode CSV cells: preserve numeric negatives while blocking formula injection."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, datetime.date):
        return value.isoformat()

    text = str(value).replace("\x00", "")
    verify_no_sensitive_value(text, field_name)
    stripped_leading = text.lstrip(" ")
    if text.startswith(CSV_DANGEROUS_PREFIX_CHARS) or stripped_leading.startswith(
        CSV_DANGEROUS_PREFIX_CHARS
    ):
        return f"{CSV_FORMULA_PREFIX}{text}"
    return text


def _write_csv_string(headers: tuple[str, ...], rows: Sequence[Sequence[object]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, dialect="excel", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow([sanitize_csv_cell(h, field_name="csv_header") for h in headers])
    for row in rows:
        writer.writerow([sanitize_csv_cell(cell, field_name="csv_cell") for cell in row])
    return buf.getvalue()


def export_report_csv(
    report: RegionalOperationalReport,
    table_type: CsvTableType,
) -> CsvExportArtifact:
    """Export one deterministic UTF-8 CSV table with formula-injection protection."""
    as_of_iso = report.snapshot_metadata.as_of_date.isoformat()
    headers: tuple[str, ...]
    rows: list[tuple[object, ...]]

    if table_type == CsvTableType.EXECUTIVE_KPI:
        headers = (
            "metric_id",
            "metric_name",
            "value",
            "unit",
            "evidence_classification",
            "source_module",
            "as_of_date",
            "observation_period",
            "formula_or_aggregation_rule",
        )
        rows = [
            (
                m.metric_id,
                m.metric_name,
                m.value,
                m.unit,
                m.evidence_classification.value,
                m.source_module.value,
                m.as_of_date,
                m.observation_period,
                m.formula_or_aggregation_rule,
            )
            for m in sorted(report.executive_overview.kpis, key=lambda x: x.metric_name)
        ]
    elif table_type == CsvTableType.FACILITY:
        headers = (
            "facility_id",
            "facility_name",
            "facility_type",
            "medicines_tracked",
            "critical_or_high_risk_count",
            "at_risk_expiry_batch_count",
            "completed_simulated_transfers",
            "procurement_suggestions",
            "insufficient_record_label",
            "as_of_date",
        )
        rows = [
            (
                r.facility_id,
                r.facility_name,
                r.facility_type,
                r.medicines_tracked,
                r.critical_or_high_risk_medicine_count,
                r.at_risk_expiry_batch_count,
                r.completed_simulated_transfers,
                r.procurement_suggestion_count,
                r.insufficient_record_label,
                as_of_iso,
            )
            for r in report.facility_report.rows
        ]
    elif table_type == CsvTableType.MEDICINE:
        headers = (
            "medicine_id",
            "medicine_name",
            "unit",
            "criticality",
            "facilities_storing",
            "historical_consumption_total",
            "forecast_daily_demand_total",
            "total_usable_batch_inventory",
            "projected_wastage_units",
            "committed_procurement_units",
            "conditional_procurement_units",
            "dependency_hhi",
            "as_of_date",
        )
        rows = [
            (
                r.medicine_id,
                r.medicine_name,
                r.unit,
                r.criticality.value,
                r.facilities_storing_count,
                r.historical_consumption_total,
                r.forecast_daily_demand_total,
                r.total_usable_batch_inventory,
                r.projected_wastage_units,
                r.committed_procurement_units,
                r.conditional_procurement_units,
                r.dependency_hhi,
                as_of_iso,
            )
            for r in report.medicine_report.rows
        ]
    elif table_type == CsvTableType.STOCKOUT:
        headers = (
            "facility_id",
            "medicine_id",
            "unit",
            "usable_stock",
            "daily_forecast",
            "days_of_cover",
            "predicted_stockout_date",
            "risk_tier",
            "confidence_status",
            "evidence_classification",
            "as_of_date",
        )
        rows = [
            (
                r.facility_id,
                r.medicine_id,
                r.unit,
                r.usable_stock,
                r.daily_forecast,
                r.days_of_cover,
                r.predicted_stockout_date,
                r.risk_tier.value,
                r.confidence_status.value,
                r.evidence_classification.value,
                as_of_iso,
            )
            for r in report.stockout_expiry_report.stockout_rows
        ]
    elif table_type == CsvTableType.EXPIRY_BATCH:
        headers = (
            "facility_id",
            "medicine_id",
            "batch_id",
            "unit",
            "expiry_date",
            "remaining_shelf_life_days",
            "original_quantity",
            "is_already_expired",
            "projected_wastage",
            "expiry_risk",
            "recommendation",
            "evidence_classification",
        )
        rows = [
            (
                r.facility_id,
                r.medicine_id,
                r.batch_id,
                r.unit,
                r.expiry_date,
                r.remaining_shelf_life_days,
                r.original_quantity,
                r.is_already_expired,
                r.projected_wastage,
                r.expiry_risk.value,
                r.recommendation.value,
                r.evidence_classification.value,
            )
            for r in report.stockout_expiry_report.expiry_batch_rows
        ]
    elif table_type == CsvTableType.REDISTRIBUTION:
        headers = (
            "proposal_id",
            "from_facility_id",
            "to_facility_id",
            "medicine_id",
            "unit",
            "proposed_quantity",
            "workflow_status",
            "approved_quantity",
            "completed_simulated_quantity",
            "hypothetical_wastage_avoided",
            "quantity_epistemic",
            "wastage_avoidance_epistemic",
        )
        rows = [
            (
                r.proposal_id,
                r.from_facility_id,
                r.to_facility_id,
                r.medicine_id,
                r.unit,
                r.proposed_quantity,
                r.workflow_status,
                r.approved_quantity,
                r.completed_simulated_quantity,
                r.hypothetical_wastage_avoided,
                r.quantity_epistemic.value,
                r.wastage_avoidance_epistemic.value,
            )
            for r in report.redistribution_report.rows
        ]
    elif table_type == CsvTableType.PROCUREMENT:
        headers = (
            "suggestion_id",
            "facility_id",
            "medicine_id",
            "unit",
            "supplier_id",
            "baseline_order_quantity",
            "committed_order_quantity",
            "conditional_order_quantity",
            "procurement_action",
            "procurement_approval_status",
            "monetary_valuation_status",
            "as_of_date",
        )
        rows = [
            (
                r.suggestion_id,
                r.facility_id,
                r.medicine_id,
                r.unit,
                r.supplier_id,
                r.baseline_order_quantity,
                r.committed_order_quantity,
                r.conditional_order_quantity,
                r.procurement_action.value,
                r.procurement_approval_status,
                r.monetary_valuation_status.value,
                as_of_iso,
            )
            for r in report.procurement_report.rows
        ]
    elif table_type == CsvTableType.SUPPLIER:
        headers = (
            "supplier_id",
            "supplier_name",
            "medicines_count",
            "recorded_delivery_count",
            "recorded_delay_count",
            "recorded_average_delay_days",
            "missing_delivery_history",
            "reliability_assessment",
            "hypothetical_digital_twin_delay_days",
            "as_of_date",
        )
        rows = [
            (
                r.supplier_id,
                r.supplier_name,
                len(r.medicines_supplied),
                r.recorded_delivery_count,
                r.recorded_delay_count,
                r.recorded_average_delay_days,
                r.missing_delivery_history,
                r.reliability_assessment,
                r.hypothetical_digital_twin_delay_days,
                as_of_iso,
            )
            for r in report.supplier_report.rows
        ]
    elif table_type == CsvTableType.BOTTLENECK:
        headers = (
            "finding_id",
            "finding_type",
            "severity",
            "evidence_classification",
            "confidence_status",
            "normalized_priority_index",
            "affected_facilities",
            "affected_medicines",
            "as_of_date",
        )
        rows = [
            (
                f.finding_id,
                f.finding_type.value,
                f.severity.value,
                f.evidence_classification.value,
                f.confidence_status.value,
                f.score_dimensions.normalized_priority_index,
                "|".join(f.affected_facility_ids),
                "|".join(f.affected_medicine_ids),
                as_of_iso,
            )
            for f in report.network_report.findings
        ]
    else:
        headers = (
            "issue_id",
            "affected_entity",
            "source_module",
            "issue_type",
            "severity",
            "observation_window",
            "impact_on_report_interpretation",
            "suggested_review_action",
        )
        rows = [
            (
                r.issue_id,
                r.affected_entity,
                r.source_module.value,
                r.issue_type,
                r.severity.value,
                r.observation_window,
                r.impact_on_report_interpretation,
                r.suggested_review_action,
            )
            for r in report.data_quality_report.issues
        ]

    content = _write_csv_string(headers, rows)
    return CsvExportArtifact(
        table_type=table_type,
        filename=f"{report.report_id}_{table_type.value.lower()}.csv",
        headers=headers,
        row_count=len(rows),
        content_utf8=content,
    )


def export_all_report_csvs(
    report: RegionalOperationalReport,
) -> dict[CsvTableType, CsvExportArtifact]:
    """Generate all 10 CSV tables deterministically for one RegionalOperationalReport."""
    return {t: export_report_csv(report, t) for t in CsvTableType}
