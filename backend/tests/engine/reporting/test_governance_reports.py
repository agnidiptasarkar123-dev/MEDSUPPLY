from app.core.security.passwords import PasswordService
from app.core.security.permissions import UserRole
from app.engine.reporting import (
    AuditVerificationState,
    SanitisedDecisionSummaryRecord,
    create_report_snapshot,
    generate_operational_report,
    read_sanitised_governance_from_db,
    resolve_authorised_scope,
)
from app.models.audit_log import AuditLogEntry
from app.models.user import User
from app.models.workflow import WorkflowRecord
from app.schemas.approvals import ApproveWorkflowRequest
from app.schemas.audit import AuditAction
from app.services.approval_service import approve_transfer_workflow
from app.services.audit_service import append_audit_event
from app.services.user_service import bootstrap_initial_admin, create_user

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.reporting.helpers import make_full_reporting_snapshot
from tests.module06_helpers import STRONG_PASS, make_temp_sqlite_db, seed_transfer_and_state


def test_governance_report_not_verified_without_verification_and_strips_secrets() -> None:
    snap_unv = make_full_reporting_snapshot(audit_verified=None)
    rep_unv = generate_operational_report(snap_unv)
    assert rep_unv.governance_report.audit_verification_state == AuditVerificationState.NOT_VERIFIED
    assert rep_unv.governance_report.audit_verified is None

    snap_fail = make_full_reporting_snapshot(audit_verified=False)
    rep_fail = generate_operational_report(snap_fail)
    assert rep_fail.governance_report.audit_verification_state == AuditVerificationState.FAILED
    assert rep_fail.governance_report.audit_verified is False

    snap_ok = make_full_reporting_snapshot(audit_verified=True)
    dec_app = SanitisedDecisionSummaryRecord(
        decision_id="DEC-GOV-APP",
        workflow_id="WF-TRF-1",
        recommendation_type="TRANSFER",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        actor_role="SUPPLY_MANAGER",
        decision_type="APPROVE",
        reviewed_quantity=10,
        prior_status="PROPOSED",
        new_status="APPROVED",
        decided_date=AS_OF,
    )
    snap_with_dec = create_report_snapshot(
        snapshot_id="REP-GOV-DEC",
        as_of_date=snap_ok.metadata.as_of_date,
        reporting_period_start=snap_ok.metadata.reporting_period_start,
        reporting_period_end=snap_ok.metadata.reporting_period_end,
        facilities=snap_ok.facilities,
        medicines=snap_ok.medicines,
        workflows=snap_ok.workflows,
        decisions=(dec_app,),
        audit_verification=snap_ok.audit_verification,
    )
    rep_ok = generate_operational_report(snap_with_dec)
    assert rep_ok.governance_report.audit_verification_state == AuditVerificationState.VERIFIED
    assert rep_ok.governance_report.approval_count == 1
    assert rep_ok.governance_report.transfer_decisions_count == 1

    # Viewer role suppresses actor_role_distribution
    vw_scope = resolve_authorised_scope(role=UserRole.VIEWER, is_active=True)
    rep_vw = generate_operational_report(snap_with_dec, scope=vw_scope)
    assert rep_vw.governance_report.actor_role_distribution == {}


def test_sqlite_read_adapter_reads_governance_readonly_without_secrets() -> None:
    _, eng, session_factory = make_temp_sqlite_db()
    pw = PasswordService(time_cost=1, memory_cost_kib=1024, parallelism=1)
    try:
        with session_factory() as db:
            admin = bootstrap_initial_admin(
                db,
                username="admin_gov",
                password=STRONG_PASS,
                password_service=pw,
                request_id="REQ-GOV-ADM",
            )
            pharm_view = create_user(
                db,
                actor=admin,
                username="pharm_gov",
                password=STRONG_PASS,
                role=UserRole.PHARMACIST,
                assigned_facility_id="FAC-RECV",
                password_service=pw,
                request_id="REQ-GOV-PHM",
            )
            pharm = db.get(User, pharm_view.id)
            assert pharm is not None
            wf = seed_transfer_and_state(db)
            mgr_view = create_user(
                db,
                actor=admin,
                username="mgr_gov",
                password=STRONG_PASS,
                role=UserRole.SUPPLY_MANAGER,
                assigned_facility_id=None,
                password_service=pw,
                request_id="REQ-GOV-MGR",
            )
            mgr = db.get(User, mgr_view.id)
            assert mgr is not None
            approve_transfer_workflow(
                db,
                actor=mgr,
                workflow_id=wf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf.source_recommendation_id,
                    reviewed_quantity=wf.original_quantity,
                    expected_version=wf.version,
                ),
                idempotency_key="IDEMP-GOV-1",
                endpoint="POST:/redistribution/workflows/approve",
                request_id="REQ-GOV-APP",
            )
            append_audit_event(
                db,
                actor_user_id=admin.id,
                actor_role=admin.role,
                action=AuditAction.TRANSFER_REQUEST_CREATED,
                entity_type="WorkflowRecord",
                entity_id="WF-TEST-1",
                previous_status=None,
                new_status="PROPOSED",
                reason="Created for test.",
                request_id="REQ-1",
            )
            db.commit()

            wfs_adm, decs_adm, auds_adm, av_adm = read_sanitised_governance_from_db(
                db, actor=admin, verify_chain=True
            )
            assert len(wfs_adm) == 1
            assert len(decs_adm) == 1
            assert len(auds_adm) >= 1
            assert av_adm.verification_state == AuditVerificationState.VERIFIED
            assert "password_hash" not in wfs_adm[0].model_dump()
            assert "actor_user_id" not in auds_adm[0].model_dump()

            pharm2_view = create_user(
                db,
                actor=admin,
                username="pharm_other",
                password=STRONG_PASS,
                role=UserRole.PHARMACIST,
                assigned_facility_id="FAC-UNRELATED",
                password_service=pw,
                request_id="REQ-GOV-PHM2",
            )
            pharm_other = db.get(User, pharm2_view.id)
            assert pharm_other is not None
            wfs_other, decs_other, _, _ = read_sanitised_governance_from_db(
                db, actor=pharm_other, verify_chain=False
            )
            assert wfs_other == () and decs_other == ()

            wfs_no_ver, _, _, av_no_ver = read_sanitised_governance_from_db(
                db, actor=admin, verify_chain=False
            )
            assert len(wfs_no_ver) == 1
            assert av_no_ver.verification_state == AuditVerificationState.NOT_VERIFIED

            wfs_ph, decs_ph, auds_ph, av_ph = read_sanitised_governance_from_db(
                db, actor=pharm, verify_chain=True
            )
            assert len(wfs_ph) == 1
            assert len(decs_ph) == 1
            assert auds_ph == ()
            assert av_ph.verification_state == AuditVerificationState.NOT_VERIFIED

            # Tamper an audit row hash in DB and verify adapter flags FAILED
            row0 = db.get(AuditLogEntry, 1)
            assert row0 is not None
            row0.current_hash = "0" * 64
            db.commit()
            _, _, _, av_tamper = read_sanitised_governance_from_db(
                db, actor=admin, verify_chain=True
            )
            assert av_tamper.verification_state == AuditVerificationState.FAILED
            assert len(av_tamper.verification_errors) == 1
            assert WorkflowRecord.workflow_id is not None
    finally:
        eng.dispose()
