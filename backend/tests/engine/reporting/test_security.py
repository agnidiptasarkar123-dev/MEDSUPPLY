import pytest
from app.core.security.passwords import PasswordService
from app.core.security.permissions import UserRole
from app.engine.reporting import (
    CsvTableType,
    ReportFilter,
    ReportingAuthorizationError,
    SanitisedWorkflowSummaryRecord,
    export_report_csv,
    export_report_json,
    generate_operational_report,
    read_sanitised_governance_from_db,
    resolve_authorised_scope,
)
from app.models.audit_log import AuditLogEntry
from app.models.workflow import WorkflowRecord
from app.services.user_service import bootstrap_initial_admin
from sqlalchemy import func, select

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.reporting.helpers import make_full_reporting_snapshot
from tests.module06_helpers import STRONG_PASS, make_temp_sqlite_db, seed_transfer_and_state


def test_security_non_mutation_no_secret_export_and_facility_access_isolation() -> None:
    snap = make_full_reporting_snapshot(audit_verified=True)
    snap_before = snap.model_dump_json()

    pharm_scope = resolve_authorised_scope(
        role=UserRole.PHARMACIST, is_active=True, assigned_facility_id="FAC-RECV"
    )
    rep = generate_operational_report(snap, scope=pharm_scope)
    assert snap.model_dump_json() == snap_before

    with pytest.raises(ReportingAuthorizationError):
        generate_operational_report(
            snap, report_filter=ReportFilter(facility_ids=("FAC-DONOR",)), scope=pharm_scope
        )

    assert all(r.facility_id == "FAC-RECV" for r in rep.facility_report.rows)
    assert all(r.facility_id == "FAC-RECV" for r in rep.stockout_expiry_report.stockout_rows)

    raw_json = export_report_json(rep)
    for forbidden in ("password_hash", "access_token", "refresh_token", "csrf_token", "$argon2"):
        assert forbidden not in raw_json.lower()

    fac_csv = export_report_csv(rep, CsvTableType.FACILITY).content_utf8
    assert "FAC-DONOR" not in fac_csv

    with pytest.raises(ValueError, match="Forbidden JWT-like token"):
        SanitisedWorkflowSummaryRecord(
            workflow_id="WF-BAD",
            recommendation_type="TRANSFER",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            original_quantity=10,
            current_status="PROPOSED",
            source_recommendation_id="eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature123",
            source_snapshot_fingerprint="FP-1",
            created_date=AS_OF,
            updated_date=AS_OF,
        )

    _, eng, session_factory = make_temp_sqlite_db()
    pw = PasswordService(time_cost=1, memory_cost_kib=1024, parallelism=1)
    try:
        with session_factory() as db:
            adm = bootstrap_initial_admin(
                db,
                username="adm_ro",
                password=STRONG_PASS,
                password_service=pw,
                request_id="REQ-SEC-1",
            )
            seed_transfer_and_state(db)
            db.commit()
            wf_before = int(db.scalar(select(func.count()).select_from(WorkflowRecord)) or 0)
            aud_before = int(db.scalar(select(func.count()).select_from(AuditLogEntry)) or 0)
            _ = read_sanitised_governance_from_db(db, actor=adm, verify_chain=True)
            wf_after = int(db.scalar(select(func.count()).select_from(WorkflowRecord)) or 0)
            aud_after = int(db.scalar(select(func.count()).select_from(AuditLogEntry)) or 0)
            assert wf_after == wf_before
            assert aud_after == aud_before
    finally:
        eng.dispose()
