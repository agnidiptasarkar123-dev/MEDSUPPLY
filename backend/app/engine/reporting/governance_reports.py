import datetime
from collections import defaultdict
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security.permissions import Permission, has_permission
from app.engine.reporting.constants import AuditVerificationState
from app.engine.reporting.domain import (
    AuditVerificationSnapshot,
    AuthorisedReportScope,
    GovernanceAuditReport,
    ReportFilter,
    ReportSnapshot,
    SanitisedAuditSummaryRecord,
    SanitisedDecisionSummaryRecord,
    SanitisedWorkflowSummaryRecord,
)
from app.engine.reporting.filters import facility_allowed, medicine_allowed
from app.engine.reporting.validation import compute_canonical_sha256
from app.models.approval_decision import ApprovalDecision
from app.models.audit_log import AuditLogEntry
from app.models.user import User
from app.models.workflow import WorkflowRecord
from app.services.audit_service import verify_audit_chain


def read_sanitised_governance_from_db(
    db: Session,
    *,
    actor: User | None = None,
    scope: AuthorisedReportScope | None = None,
    verify_chain: bool = False,
) -> tuple[
    tuple[SanitisedWorkflowSummaryRecord, ...],
    tuple[SanitisedDecisionSummaryRecord, ...],
    tuple[SanitisedAuditSummaryRecord, ...],
    AuditVerificationSnapshot,
]:
    """Read Module 06 persisted governance records read-only and strip all secrets/user IDs."""
    assigned_fac = (
        scope.assigned_facility_id
        if scope is not None
        else (actor.assigned_facility_id if actor is not None else None)
    )
    allow_audit = (
        scope.allow_audit_details
        if scope is not None
        else (
            actor is not None
            and has_permission(
                role=actor.role, is_active=actor.is_active, permission=Permission.AUDIT_READ
            )
        )
    )

    wf_rows = db.scalars(select(WorkflowRecord).order_by(WorkflowRecord.workflow_id)).all()
    sanitised_wfs: list[SanitisedWorkflowSummaryRecord] = []
    allowed_wf_ids: set[str] = set()
    wf_fac_med: dict[str, tuple[str, str, str]] = {}
    for wf in wf_rows:
        if (
            assigned_fac is not None
            and wf.facility_id != assigned_fac
            and wf.to_facility_id != assigned_fac
        ):
            continue
        rec_type: Literal["TRANSFER", "PROCUREMENT"] = (
            "TRANSFER" if wf.recommendation_type == "TRANSFER" else "PROCUREMENT"
        )
        allowed_wf_ids.add(wf.workflow_id)
        wf_fac_med[wf.workflow_id] = (rec_type, wf.facility_id, wf.medicine_id)
        sanitised_wfs.append(
            SanitisedWorkflowSummaryRecord(
                workflow_id=wf.workflow_id,
                recommendation_type=rec_type,
                facility_id=wf.facility_id,
                to_facility_id=wf.to_facility_id,
                medicine_id=wf.medicine_id,
                batch_id=wf.batch_id,
                original_quantity=wf.original_quantity,
                current_status=wf.current_status,
                source_recommendation_id=wf.source_recommendation_id,
                source_snapshot_fingerprint=wf.source_snapshot_fingerprint,
                created_date=wf.created_at.date(),
                updated_date=wf.updated_at.date(),
            )
        )

    dec_rows = db.scalars(
        select(ApprovalDecision).order_by(ApprovalDecision.decided_at, ApprovalDecision.decision_id)
    ).all()
    sanitised_decs: list[SanitisedDecisionSummaryRecord] = []
    for dec in dec_rows:
        if dec.workflow_id not in allowed_wf_ids:
            continue
        rec_t, fid, mid = wf_fac_med[dec.workflow_id]
        sanitised_decs.append(
            SanitisedDecisionSummaryRecord(
                decision_id=dec.decision_id,
                workflow_id=dec.workflow_id,
                recommendation_type="TRANSFER" if rec_t == "TRANSFER" else "PROCUREMENT",
                facility_id=fid,
                medicine_id=mid,
                actor_role=dec.actor_role,
                decision_type=dec.decision_type,
                rejection_category=dec.rejection_category,
                reviewed_quantity=dec.reviewed_quantity,
                prior_status=dec.prior_status,
                new_status=dec.new_status,
                decided_date=dec.decided_at.date(),
            )
        )

    sanitised_audits: list[SanitisedAuditSummaryRecord] = []
    verification_snapshot = AuditVerificationSnapshot()
    if allow_audit:
        aud_rows = db.scalars(select(AuditLogEntry).order_by(AuditLogEntry.sequence_number)).all()
        for entry in aud_rows:
            sanitised_audits.append(
                SanitisedAuditSummaryRecord(
                    sequence_number=entry.sequence_number,
                    event_id=entry.event_id,
                    facility_id=None,
                    actor_role=entry.actor_role,
                    action=entry.action,
                    entity_type=entry.entity_type,
                    entity_id=entry.entity_id,
                    previous_status=entry.previous_status,
                    new_status=entry.new_status,
                    event_date=datetime.date.fromisoformat(entry.event_timestamp_iso[:10]),
                )
            )
        if verify_chain:
            res = verify_audit_chain(db)
            errs = (
                (
                    f"Failure {res.verification_failure_type} at sequence "
                    f"{res.first_invalid_sequence}",
                )
                if not res.verified and res.verification_failure_type is not None
                else ()
            )
            verification_snapshot = AuditVerificationSnapshot(
                verification_performed=True,
                verification_state=(
                    AuditVerificationState.VERIFIED
                    if res.verified
                    else AuditVerificationState.FAILED
                ),
                verified=res.verified,
                total_entries_checked=res.total_entries_checked,
                first_invalid_sequence=res.first_invalid_sequence,
                verification_failure_type=(
                    res.verification_failure_type.value
                    if res.verification_failure_type is not None
                    else None
                ),
                chain_head_hash_ref=(res.chain_head_hash[:16] if res.chain_head_hash else None),
                last_verified_sequence=res.last_verified_sequence,
                verification_timestamp=res.verification_timestamp,
                verification_errors=errs,
            )

    return (
        tuple(sanitised_wfs),
        tuple(sanitised_decs),
        tuple(sanitised_audits),
        verification_snapshot,
    )


def build_governance_audit_report(
    snapshot: ReportSnapshot,
    report_filter: ReportFilter,
    scope: AuthorisedReportScope | None = None,
) -> GovernanceAuditReport:
    """Build Category 10 GovernanceAuditReport enforcing strict audit privacy and state accuracy."""
    as_of = snapshot.metadata.as_of_date
    report_id = compute_canonical_sha256(
        "RPT-GOV",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    matching_wfs = [
        wf
        for wf in snapshot.workflows
        if (
            facility_allowed(wf.facility_id, report_filter)
            or (
                wf.to_facility_id is not None and facility_allowed(wf.to_facility_id, report_filter)
            )
        )
        and medicine_allowed(wf.medicine_id, report_filter)
        and (
            not report_filter.workflow_statuses
            or wf.current_status in report_filter.workflow_statuses
        )
    ]

    wf_status_counts: dict[str, int] = defaultdict(int)
    pending_count = 0
    for wf in matching_wfs:
        wf_status_counts[wf.current_status] += 1
        if wf.current_status in {"PROPOSED", "PENDING", "REQUIRES_REVIEW"}:
            pending_count += 1

    wf_id_set = {wf.workflow_id for wf in matching_wfs}
    matching_decs = [
        d
        for d in snapshot.decisions
        if facility_allowed(d.facility_id, report_filter)
        and medicine_allowed(d.medicine_id, report_filter)
        and (
            not report_filter.workflow_statuses
            or d.workflow_id in wf_id_set
            or d.new_status in report_filter.workflow_statuses
        )
    ]

    approvals = 0
    rejections = 0
    trf_decs = 0
    prc_decs = 0
    role_dist: dict[str, int] = defaultdict(int)
    rej_cat_dist: dict[str, int] = defaultdict(int)
    dec_dates = sorted({d.decided_date for d in matching_decs})

    allow_roles = scope.allow_actor_role_details if scope is not None else True
    for d in matching_decs:
        if d.new_status == "APPROVED":
            approvals += 1
        if d.new_status == "REJECTED":
            rejections += 1
            cat = d.rejection_category or "UNSPECIFIED"
            rej_cat_dist[cat] += 1
        if d.recommendation_type == "TRANSFER":
            trf_decs += 1
        else:
            prc_decs += 1
        if allow_roles:
            role_dist[d.actor_role] += 1

    av = snapshot.audit_verification
    audit_hist_available = len(snapshot.audit_entries) > 0 or av.verification_performed
    if av.verification_state == AuditVerificationState.NOT_VERIFIED:
        disclosure = (
            "Audit chain verification was not performed against persisted ledger; status "
            "reported as NOT_VERIFIED without assuming integrity."
        )
    elif av.verification_state == AuditVerificationState.FAILED:
        disclosure = "Audit chain verification FAILED; inspect verification_errors immediately."
    else:
        disclosure = "Audit chain integrity cryptographically verified over all checked sequences."

    return GovernanceAuditReport(
        report_id=report_id,
        as_of_date=as_of,
        workflow_counts_by_status=dict(sorted(wf_status_counts.items())),
        approval_count=approvals,
        rejection_count=rejections,
        pending_decisions_count=pending_count,
        transfer_decisions_count=trf_decs,
        procurement_decisions_count=prc_decs,
        actor_role_distribution=dict(sorted(role_dist.items())) if allow_roles else {},
        decision_dates=tuple(dec_dates),
        rejection_category_distribution=dict(sorted(rej_cat_dist.items())),
        audit_verification_state=av.verification_state,
        audit_verified=av.verified,
        audit_chain_head_reference=av.chain_head_hash_ref,
        audit_last_verified_sequence=av.last_verified_sequence,
        audit_entries_checked=av.total_entries_checked,
        audit_verification_errors=av.verification_errors,
        audit_history_available=audit_hist_available,
        governance_disclosure=disclosure,
    )
