import math
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import (
    AppContainer,
    AuthContext,
    enforce_write_rate_limit,
    get_container,
    get_db,
    get_request_id,
    require_permission,
)
from app.core.security.permissions import Permission
from app.engine.reporting.constants import CsvTableType
from app.schemas.common import ApiSuccessResponse, PaginationMeta, ResponseMeta
from app.schemas.platform import (
    GeneratedReportDetailResponse,
    GenerateReportRequest,
    PaginatedReportSummariesResponse,
    ReportCompareResponse,
    ReportCsvExportResponse,
    ReportPdfCapabilityResponse,
)
from app.services.platform_service import (
    compare_stored_reports,
    export_stored_report_csv,
    export_stored_report_json,
    export_stored_report_pdf,
    generate_and_store_report,
    get_report_detail,
    list_generated_reports,
)

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("", response_model=ApiSuccessResponse[PaginatedReportSummariesResponse])
def read_reports(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ApiSuccessResponse[PaginatedReportSummariesResponse]:
    """List persisted operational intelligence reports within caller scope."""
    data = list_generated_reports(db, actor=auth.user, page=page, page_size=page_size)
    req_id = get_request_id(request)
    total_pages = max(1, math.ceil(data.total / data.page_size))
    return ApiSuccessResponse(
        data=data,
        request_id=req_id,
        meta=ResponseMeta(
            request_id=req_id,
            pagination=PaginationMeta(
                total=data.total,
                page=data.page,
                page_size=data.page_size,
                total_pages=total_pages,
            ),
        ),
    )


@router.post("/generate", response_model=ApiSuccessResponse[GeneratedReportDetailResponse])
def post_generate_report(
    payload: GenerateReportRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[GeneratedReportDetailResponse]:
    """Generate and persist a unified deterministic Module 09 operational report."""
    enforce_write_rate_limit(bucket="reports.generate", auth=auth, container=container)
    detail = generate_and_store_report(db, actor=auth.user, req=payload)
    return ApiSuccessResponse(data=detail, request_id=get_request_id(request))


@router.get("/compare", response_model=ApiSuccessResponse[ReportCompareResponse])
def read_compare_reports(
    previous_report_id: Annotated[str, Query(min_length=2, max_length=128)],
    current_report_id: Annotated[str, Query(min_length=2, max_length=128)],
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[ReportCompareResponse]:
    """Compare two generated Module 09 operational reports."""
    data = compare_stored_reports(
        db,
        actor=auth.user,
        previous_report_id=previous_report_id,
        current_report_id=current_report_id,
    )
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))


@router.get("/{report_id}", response_model=ApiSuccessResponse[GeneratedReportDetailResponse])
def read_single_report(
    report_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[GeneratedReportDetailResponse]:
    """Retrieve a single stored operational report within actor scope."""
    data = get_report_detail(db, actor=auth.user, report_id=report_id)
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))


@router.get("/{report_id}/export/json")
def download_report_json(
    report_id: str,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Download deterministic, secret-free canonical Module 09 report JSON."""
    raw = export_stored_report_json(db, actor=auth.user, report_id=report_id)
    return Response(
        content=raw,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{report_id}.json"'},
    )


@router.get(
    "/{report_id}/export/csv",
    response_model=ApiSuccessResponse[ReportCsvExportResponse],
)
def read_report_csv_export(
    report_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    table_type: Annotated[CsvTableType, Query()] = CsvTableType.EXECUTIVE_KPI,
) -> ApiSuccessResponse[ReportCsvExportResponse]:
    """Return formula-injection-safe CSV export content for one Module 09 table."""
    data = export_stored_report_csv(db, actor=auth.user, report_id=report_id, table_type=table_type)
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))


@router.get(
    "/{report_id}/export/pdf",
    response_model=ApiSuccessResponse[ReportPdfCapabilityResponse],
)
def read_report_pdf_export(
    report_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[ReportPdfCapabilityResponse]:
    """Return honest PDF availability status and PrintReadyReportDocument contract."""
    data = export_stored_report_pdf(db, actor=auth.user, report_id=report_id)
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))
