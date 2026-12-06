import importlib.util

import pytest
from app.engine.reporting import (
    CsvTableType,
    PdfCapabilityStatus,
    PrintReadyReportDocument,
    detect_pdf_capability,
    export_report_csv,
    export_report_json,
    export_report_pdf,
    generate_operational_report,
)

from tests.engine.reporting.helpers import make_full_reporting_snapshot


class _WorkingPdfRenderer:
    def render(self, document: PrintReadyReportDocument) -> bytes:
        text = f"{document.title}|{document.report_id}|pages={document.logical_page_count}"
        return b"%PDF-1.4\n%" + text.encode("utf-8")


class _BrokenPdfRenderer:
    def render(self, document: PrintReadyReportDocument) -> bytes:
        raise RuntimeError("Simulated PDF backend failure")


def test_pdf_export_degrades_gracefully_and_supports_isolated_renderer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snap = make_full_reporting_snapshot()
    rep = generate_operational_report(snap)

    # Default (no reportlab installed) gracefully degrades while returning PrintReadyReportDocument
    res_unavail = export_report_pdf(rep)
    assert res_unavail.available is False
    assert res_unavail.capability_status == PdfCapabilityStatus.UNAVAILABLE_NO_DEPENDENCY
    assert res_unavail.pdf_bytes is None
    assert res_unavail.print_ready_document.logical_page_count >= 1

    # Simulated installed reportlab branch cleanly detected
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda name: object() if name == "reportlab" else None
    )
    assert detect_pdf_capability() == PdfCapabilityStatus.AVAILABLE
    monkeypatch.undo()

    # Broken renderer degrades safely and never breaks JSON or CSV exports
    res_fail = export_report_pdf(rep, renderer=_BrokenPdfRenderer())
    assert res_fail.available is False
    assert res_fail.capability_status == PdfCapabilityStatus.RENDER_FAILED
    assert "Simulated PDF backend failure" in (res_fail.failure_reason or "")
    assert len(export_report_json(rep)) > 100
    assert export_report_csv(rep, CsvTableType.EXECUTIVE_KPI).row_count >= 1

    # Working isolated renderer succeeds cleanly
    res_ok = export_report_pdf(rep, renderer=_WorkingPdfRenderer())
    assert res_ok.available is True
    assert res_ok.capability_status == PdfCapabilityStatus.AVAILABLE
    assert res_ok.pdf_bytes is not None and res_ok.pdf_bytes.startswith(b"%PDF-1.4")
