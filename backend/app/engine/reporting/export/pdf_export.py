import importlib.util
from typing import Protocol, runtime_checkable

from app.engine.reporting.constants import PdfCapabilityStatus
from app.engine.reporting.domain import (
    DataQualityReport,
    ExecutiveNarrative,
    ExecutiveOverviewReport,
    PdfExportResult,
    PrintReadyReportDocument,
    PrintReadySection,
    RegionalOperationalReport,
    ReportSnapshot,
)


@runtime_checkable
class PdfRendererProtocol(Protocol):
    """Isolated optional interface rendering a PrintReadyReportDocument to PDF bytes."""

    def render(self, document: PrintReadyReportDocument) -> bytes:
        """Render structured print-ready report contract into PDF bytes."""


def detect_pdf_capability() -> PdfCapabilityStatus:
    """Detect optional compatible PDF library availability without heavy imports."""
    if importlib.util.find_spec("reportlab") is not None:
        return PdfCapabilityStatus.AVAILABLE
    return PdfCapabilityStatus.UNAVAILABLE_NO_DEPENDENCY


def build_print_ready_document(
    *,
    report_id: str,
    snapshot: ReportSnapshot,
    executive: ExecutiveOverviewReport,
    narrative: ExecutiveNarrative,
    data_quality: DataQualityReport,
) -> PrintReadyReportDocument:
    """Construct accessible, structured print-ready tables derived from report contracts."""
    kpi_rows = tuple(
        (
            m.metric_name,
            str(m.value),
            m.unit,
            m.evidence_classification.value,
            m.source_module.value,
        )
        for m in executive.kpis
    )
    dq_rows = tuple(
        (
            i.affected_entity,
            i.source_module.value,
            i.issue_type,
            i.severity.value,
            i.impact_on_report_interpretation,
        )
        for i in data_quality.issues
    )
    sections = (
        PrintReadySection(
            heading="Executive KPI Summary",
            headers=("Metric", "Value", "Unit", "Classification", "Source Module"),
            rows=kpi_rows,
            notes=(
                f"Inventory usable stock by unit: {executive.usable_stock_by_unit}",
                f"Audit verification state: {executive.audit_verification_state.value}",
            ),
        ),
        PrintReadySection(
            heading="Data Quality & Missing Evidence Disclosures",
            headers=("Entity", "Source Module", "Issue Type", "Severity", "Impact"),
            rows=dq_rows
            or (("NONE", "ALL", "NO_ISSUES_IN_PAGE", "LOW", "No issues in current page."),),
            notes=(
                "No missing observation is converted into zero consumption.",
                "Financial costs/ROI are marked UNAVAILABLE_NO_COST_DATA.",
            ),
        ),
    )
    summary_lines = tuple(f"Q{s.question_number}: {s.answer}" for s in narrative.sections)
    disclosures = (
        f"Data-quality issues identified: {data_quality.total_issues}",
        f"Snapshot ID: {snapshot.metadata.report_snapshot_id}",
        f"Snapshot Fingerprint: {snapshot.metadata.snapshot_fingerprint}",
    )
    methodology = (
        "All upstream module calculations (Modules 01-08) are authoritative and unmodified.",
        (
            "Projected, Proposed, Confirmed, Observed, and Hypothetical values remain strictly "
            "separated."
        ),
        "Digital Twin scenario outcomes are counterfactual simulations, never historical actuals.",
    )
    logical_pages = max(1, 1 + (len(kpi_rows) + len(dq_rows)) // 20)
    return PrintReadyReportDocument(
        title="MedSupply Regional Operational Intelligence Report",
        reporting_period=executive.reporting_period,
        snapshot_date=executive.as_of_date,
        report_id=report_id,
        executive_summary=summary_lines,
        sections=sections,
        data_quality_disclosures=disclosures,
        methodology_notes=methodology,
        logical_page_count=logical_pages,
    )


def export_report_pdf(
    report: RegionalOperationalReport,
    *,
    renderer: PdfRendererProtocol | None = None,
) -> PdfExportResult:
    """Export PDF via optional adapter; returns PrintReadyReportDocument on fallback."""
    doc = report.print_ready_document
    if renderer is not None:
        try:
            rendered = renderer.render(doc)
        except Exception as exc:
            return PdfExportResult(
                capability_status=PdfCapabilityStatus.RENDER_FAILED,
                available=False,
                pdf_bytes=None,
                failure_reason=f"Optional PDF renderer failed safely: {exc}",
                print_ready_document=doc,
            )
        return PdfExportResult(
            capability_status=PdfCapabilityStatus.AVAILABLE,
            available=True,
            pdf_bytes=rendered,
            failure_reason=None,
            print_ready_document=doc,
        )

    cap = detect_pdf_capability()
    return PdfExportResult(
        capability_status=cap,
        available=False,
        pdf_bytes=None,
        failure_reason=(
            "No compatible optional PDF rendering library installed in environment; "
            "returning structured PrintReadyReportDocument without blocking JSON or CSV exports."
        ),
        print_ready_document=doc,
    )
