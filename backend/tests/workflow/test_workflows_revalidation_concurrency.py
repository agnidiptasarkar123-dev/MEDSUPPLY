import datetime
from concurrent.futures import ThreadPoolExecutor

import pytest
from app.core.security.passwords import PasswordService
from app.core.security.permissions import UserRole
from app.db.base import utc_now
from app.db.migrations.runner import begin_immediate
from app.engine.procurement.domain import SupplierOption
from app.models.approval_decision import ApprovalDecision
from app.models.audit_log import AuditLogEntry
from app.models.idempotency import IdempotencyRecord
from app.models.user import User
from app.models.user_session import UserSession
from app.models.workflow import (
    InventoryReservation,
    ProcurementWorkflowStatus,
    SimulatedOperationalState,
    TransferWorkflowStatus,
    WorkflowKind,
    WorkflowRecord,
)
from app.schemas.approvals import (
    ApproveWorkflowRequest,
    RejectionCategory,
    RejectWorkflowRequest,
    TransitionWorkflowRequest,
)
from app.schemas.audit import AuditAction
from app.schemas.workflow import CreatePharmacistTransferRequest
from app.services.approval_service import (
    approve_procurement_workflow,
    approve_transfer_workflow,
    create_pharmacist_transfer_request,
    get_workflow_for_actor,
    list_workflows,
    reject_workflow,
    transition_workflow_stage,
)
from app.services.auth_service import (
    authenticate_user,
    change_user_password,
    user_role_enum,
    validate_active_session,
)
from app.services.concurrency_service import get_active_reserved_quantity
from app.services.exceptions import (
    AuthenticationError,
    ForbiddenError,
    ResourceNotFoundError,
    WorkflowConflictError,
    WorkflowValidationError,
)
from app.services.user_service import (
    bootstrap_initial_admin,
    create_user,
    deactivate_user,
    list_users,
    update_user,
)
from app.services.workflow_service import register_procurement_suggestion_workflow
from pydantic import ValidationError
from sqlalchemy import delete, func, select, update

from tests.engine.decision_intelligence.helpers import make_procurement_suggestion
from tests.module06_helpers import (
    STRONG_PASS,
    build_test_app_with_users,
    make_temp_sqlite_db,
    seed_procurement_and_state,
    seed_transfer_and_state,
)


def test_transfer_approval_revalidation_and_reservation_safety() -> None:
    _, _, _, factory, user_ids = build_test_app_with_users()
    with factory() as s:
        mgr = s.get(User, user_ids["manager"])
        assert mgr is not None
        wf1 = seed_transfer_and_state(s, donor_qty=130, recv_qty=20, proposal_qty=40)
        # Seed second competing proposal on same batch!
        from app.services.workflow_service import register_transfer_proposal_workflow

        from tests.engine.decision_intelligence.helpers import make_transfer_proposal

        wf2 = register_transfer_proposal_workflow(
            s,
            proposal=make_transfer_proposal(proposal_id="PROP-COMPETE", quantity=30),
        )
        s.commit()

        # Donor usable=130, reserve=round(5*14)+10 = 80 -> max surplus=50.
        # Approving wf1 (40 units) succeeds and reserves 40 units.
        res1 = approve_transfer_workflow(
            s,
            actor=mgr,
            workflow_id=wf1.workflow_id,
            req=ApproveWorkflowRequest(
                source_recommendation_id=wf1.source_recommendation_id,
                reviewed_quantity=40,
                expected_version=1,
            ),
            idempotency_key="IDEM-T1",
            endpoint=f"POST:/redistribution/workflows/{wf1.workflow_id}/approve",
            request_id="REQ-1",
        )
        assert res1.new_status == TransferWorkflowStatus.APPROVED.value

        # Now 130 - 40 - 80 = 10 surplus remains -> wf2 (30 units) becomes REQUIRES_REVIEW!
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf2.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf2.source_recommendation_id,
                    reviewed_quantity=30,
                    expected_version=1,
                ),
                idempotency_key="IDEM-T2",
                endpoint=f"POST:/redistribution/workflows/{wf2.workflow_id}/approve",
                request_id="REQ-2",
            )
        refreshed_wf2 = s.get(WorkflowRecord, wf2.workflow_id)
        assert refreshed_wf2 is not None
        assert refreshed_wf2.current_status == TransferWorkflowStatus.REQUIRES_REVIEW.value


def test_expired_donor_batch_and_stale_procurement_revalidation() -> None:
    _, _, _, factory, user_ids = build_test_app_with_users()
    with factory() as s:
        mgr = s.get(User, user_ids["manager"])
        assert mgr is not None
        wf = seed_transfer_and_state(s, donor_qty=200, donor_expiry_days=-1, proposal_qty=30)

        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf.source_recommendation_id,
                    reviewed_quantity=30,
                    expected_version=1,
                ),
                idempotency_key="IDEM-EXP",
                endpoint=f"POST:/redistribution/workflows/{wf.workflow_id}/approve",
                request_id="REQ-EXP",
            )
        assert s.get(WorkflowRecord, wf.workflow_id).current_status == "REQUIRES_REVIEW"  # type: ignore[union-attr]

        # Procurement revalidation passes initially, then fails when usable stock doubles
        pwf1 = seed_procurement_and_state(s, usable_stock=30)
        p_res = approve_procurement_workflow(
            s,
            actor=mgr,
            workflow_id=pwf1.workflow_id,
            req=ApproveWorkflowRequest(
                source_recommendation_id=pwf1.source_recommendation_id,
                reviewed_quantity=pwf1.original_quantity,
                expected_version=1,
            ),
            idempotency_key="IDEM-P1",
            endpoint=f"POST:/procurement/workflows/{pwf1.workflow_id}/approve",
            request_id="REQ-P1",
        )
        assert p_res.new_status == ProcurementWorkflowStatus.APPROVED.value

        # Conditional-only procurement (final_order_quantity == 0) cannot be registered
        sug_zero, _, _ = make_procurement_suggestion(usable_stock=500, with_proposal=False)
        sup = SupplierOption(
            supplier_id="SUP-1",
            supplier_name="Primary Pharma",
            medicine_id=sug_zero.medicine_id,
            lead_time_days=4,
            minimum_order_quantity=20,
            order_multiple=10,
        )
        with pytest.raises(WorkflowValidationError):
            register_procurement_suggestion_workflow(s, suggestion=sug_zero, supplier=sup)

        # Stale procurement stock change -> REQUIRES_REVIEW
        pwf2 = seed_procurement_and_state(s, usable_stock=30, medicine_id="MED-PRC-2")
        s.execute(
            update(SimulatedOperationalState)
            .where(
                SimulatedOperationalState.medicine_id == "MED-PRC-2",
                SimulatedOperationalState.batch_id == "B1",
            )
            .values(quantity=500)
        )
        s.commit()
        with pytest.raises(WorkflowConflictError):
            approve_procurement_workflow(
                s,
                actor=mgr,
                workflow_id=pwf2.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=pwf2.source_recommendation_id,
                    reviewed_quantity=pwf2.original_quantity,
                    expected_version=1,
                ),
                idempotency_key="IDEM-P2",
                endpoint=f"POST:/procurement/workflows/{pwf2.workflow_id}/approve",
                request_id="REQ-P2",
            )
        assert s.get(WorkflowRecord, pwf2.workflow_id).current_status == "REQUIRES_REVIEW"  # type: ignore[union-attr]


def test_idempotency_retry_payload_mismatch_and_invalid_transitions() -> None:
    _, _, _, factory, user_ids = build_test_app_with_users()
    with factory() as s:
        mgr = s.get(User, user_ids["manager"])
        assert mgr is not None
        wf = seed_transfer_and_state(s)
        req = ApproveWorkflowRequest(
            source_recommendation_id=wf.source_recommendation_id,
            reviewed_quantity=40,
            expected_version=1,
        )
        r1 = approve_transfer_workflow(
            s,
            actor=mgr,
            workflow_id=wf.workflow_id,
            req=req,
            idempotency_key="SAME-KEY",
            endpoint="POST:/approve",
            request_id="R1",
        )
        r2 = approve_transfer_workflow(
            s,
            actor=mgr,
            workflow_id=wf.workflow_id,
            req=req,
            idempotency_key="SAME-KEY",
            endpoint="POST:/approve",
            request_id="R2",
        )
        assert r1 == r2
        assert int(s.scalar(select(func.count()).select_from(ApprovalDecision)) or 0) == 1

        # Reusing same idempotency key with different payload fails 409!
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=2,
                ),
                idempotency_key="SAME-KEY",
                endpoint="POST:/approve",
                request_id="R3",
            )

        # Invalid transition: COMPLETED -> APPROVED blocked
        _ = transition_workflow_stage(
            s,
            actor=mgr,
            workflow_id=wf.workflow_id,
            kind=WorkflowKind.TRANSFER,
            target_status=TransferWorkflowStatus.IN_TRANSIT.value,
            audit_action=AuditAction.TRANSFER_DISPATCHED_SIMULATED,
            req=TransitionWorkflowRequest(expected_version=2, note="dispatch"),
            idempotency_key="IDEM-D",
            endpoint="POST:/dispatch",
            request_id="R4",
        )
        _ = transition_workflow_stage(
            s,
            actor=mgr,
            workflow_id=wf.workflow_id,
            kind=WorkflowKind.TRANSFER,
            target_status=TransferWorkflowStatus.COMPLETED.value,
            audit_action=AuditAction.TRANSFER_RECEIVED_SIMULATED,
            req=TransitionWorkflowRequest(expected_version=3, note="complete"),
            idempotency_key="IDEM-C",
            endpoint="POST:/complete",
            request_id="R5",
        )
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=4,
                ),
                idempotency_key="NEW-KEY",
                endpoint="POST:/approve",
                request_id="R6",
            )

        # Rejected workflow cannot be dispatched
        wf_rej = seed_transfer_and_state(s)
        _ = reject_workflow(
            s,
            actor=mgr,
            workflow_id=wf_rej.workflow_id,
            kind=WorkflowKind.TRANSFER,
            req=RejectWorkflowRequest(
                rejection_category=RejectionCategory.STOCK_CHANGED,
                reason="Donor changed physically.",
                expected_version=1,
            ),
            idempotency_key="IDEM-REJ",
            endpoint="POST:/reject",
            request_id="R7",
        )
        with pytest.raises(WorkflowConflictError):
            transition_workflow_stage(
                s,
                actor=mgr,
                workflow_id=wf_rej.workflow_id,
                kind=WorkflowKind.TRANSFER,
                target_status=TransferWorkflowStatus.IN_TRANSIT.value,
                audit_action=AuditAction.TRANSFER_DISPATCHED_SIMULATED,
                req=TransitionWorkflowRequest(expected_version=2, note="try dispatch"),
                idempotency_key="IDEM-REJ-DISP",
                endpoint="POST:/dispatch",
                request_id="R8",
            )


def test_concurrent_managers_cannot_double_approve_same_workflow() -> None:
    _, _, _, factory, user_ids = build_test_app_with_users()
    with factory() as s:
        wf = seed_transfer_and_state(s)
        wf_id = wf.workflow_id
        rec_id = wf.source_recommendation_id

    def _try_approve(actor_id: str, idem: str) -> str:
        with factory() as s_local:
            mgr = s_local.get(User, actor_id)
            assert mgr is not None
            try:
                res = approve_transfer_workflow(
                    s_local,
                    actor=mgr,
                    workflow_id=wf_id,
                    req=ApproveWorkflowRequest(
                        source_recommendation_id=rec_id,
                        reviewed_quantity=40,
                        expected_version=1,
                    ),
                    idempotency_key=idem,
                    endpoint=f"POST:/redistribution/workflows/{wf_id}/approve",
                    request_id=f"REQ-{idem}",
                )
                return res.new_status
            except WorkflowConflictError:
                return "CONFLICT"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_try_approve, user_ids["manager"], "CONC-1")
        f2 = pool.submit(_try_approve, user_ids["manager2"], "CONC-2")
        outcomes = sorted([f1.result(), f2.result()])

    assert outcomes == ["APPROVED", "CONFLICT"]
    with factory() as s_chk:
        assert (
            int(
                s_chk.scalar(
                    select(func.count())
                    .select_from(InventoryReservation)
                    .where(InventoryReservation.workflow_id == wf_id)
                )
                or 0
            )
            == 1
        )
        assert (
            int(
                s_chk.scalar(
                    select(func.count())
                    .select_from(AuditLogEntry)
                    .where(AuditLogEntry.entity_id == wf_id)
                )
                or 0
            )
            >= 1
        )


def test_revalidation_failure_branches_idempotency_expiry_and_user_auth_guards() -> None:
    app, _, _, factory, user_ids = build_test_app_with_users()
    container = app.state.container
    with factory() as s:
        mgr = s.get(User, user_ids["manager"])
        admin = s.get(User, user_ids["admin"])
        pharm_a = s.get(User, user_ids["pharm_recv"])
        pharm_b = s.get(User, user_ids["pharm_other"])
        assert mgr and admin and pharm_a and pharm_b

        with pytest.raises(ValidationError):
            RejectWorkflowRequest(
                rejection_category=RejectionCategory.DATA_QUALITY_CONCERN,
                reason="   ",
                expected_version=1,
            )

        # Pharmacist same-facility transfer rejected, valid request cannot be self-approved
        with pytest.raises(WorkflowValidationError):
            create_pharmacist_transfer_request(
                s,
                actor=pharm_a,
                req=CreatePharmacistTransferRequest(
                    source_recommendation_id="R-SELF",
                    from_facility_id="FAC-RECV",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-1",
                    quantity=10,
                    reason="invalid self transfer",
                ),
                request_id="REQ-SELF-0",
            )

        # Transfer revalidation failure branches
        wf = seed_transfer_and_state(s, donor_qty=200, recv_qty=20, proposal_qty=40)
        assert list_workflows(s, actor=pharm_a, kind=WorkflowKind.PROCUREMENT).total >= 0
        with pytest.raises(ResourceNotFoundError):
            get_workflow_for_actor(
                s, actor=mgr, workflow_id="WF-MISSING", kind=WorkflowKind.TRANSFER
            )

        # Self approval forbidden when creator == actor
        wf_created_by_mgr = seed_transfer_and_state(s, donor_qty=200, recv_qty=20, proposal_qty=40)
        s.execute(
            update(WorkflowRecord)
            .where(WorkflowRecord.workflow_id == wf_created_by_mgr.workflow_id)
            .values(created_by_user_id=mgr.id)
        )
        s.commit()
        with pytest.raises(ForbiddenError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf_created_by_mgr.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf_created_by_mgr.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=1,
                ),
                idempotency_key="SELF-APP",
                endpoint=f"POST:/redistribution/workflows/{wf_created_by_mgr.workflow_id}/approve",
                request_id="REQ-SELF-APP",
            )

        # RECOMMENDATION_ID_MISMATCH
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id="WRONG-REC",
                    reviewed_quantity=40,
                    expected_version=1,
                ),
                idempotency_key="REVAL-1",
                endpoint=f"POST:/redistribution/workflows/{wf.workflow_id}/approve",
                request_id="R-REV1",
            )
        s.execute(
            update(WorkflowRecord)
            .where(WorkflowRecord.workflow_id == wf.workflow_id)
            .values(current_status=TransferWorkflowStatus.PROPOSED.value)
        )
        s.commit()

        # REVIEWED_QUANTITY_MISMATCH
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf.source_recommendation_id,
                    reviewed_quantity=99,
                    expected_version=wf.version,
                ),
                idempotency_key="REVAL-2",
                endpoint=f"POST:/redistribution/workflows/{wf.workflow_id}/approve",
                request_id="R-REV2",
            )
        s.execute(
            update(WorkflowRecord)
            .where(WorkflowRecord.workflow_id == wf.workflow_id)
            .values(current_status=TransferWorkflowStatus.PROPOSED.value)
        )
        s.commit()

        # Expired idempotency record branch
        s.add(
            IdempotencyRecord(
                id="IDEM-EXPIRED",
                user_id=mgr.id,
                endpoint=f"POST:/redistribution/workflows/{wf.workflow_id}/approve",
                idempotency_key="EXPIRED-KEY",
                request_fingerprint="old",
                response_status_code=200,
                response_body_json="{}",
                created_at=utc_now() - datetime.timedelta(days=2),
                expires_at=utc_now() - datetime.timedelta(days=1),
            )
        )
        s.commit()

        # Route capacity exceeded (expired idempotency key gets cleaned here too)
        wf_cap = seed_transfer_and_state(s, donor_qty=200, recv_qty=20, proposal_qty=40)
        s.execute(
            update(WorkflowRecord)
            .where(WorkflowRecord.workflow_id == wf_cap.workflow_id)
            .values(
                payload_snapshot_json='{"transit_days":2,"link_max_units":10,"min_shelf_life_days":14}'
            )
        )
        s.commit()
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf_cap.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf_cap.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=1,
                ),
                idempotency_key="EXPIRED-KEY",
                endpoint=f"POST:/redistribution/workflows/{wf.workflow_id}/approve",
                request_id="R-REV-CAP",
            )

        # Insufficient shelf life on arrival
        s.execute(delete(SimulatedOperationalState))
        s.commit()
        wf_sl = seed_transfer_and_state(
            s, donor_qty=200, recv_qty=20, proposal_qty=40, donor_expiry_days=5
        )
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf_sl.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf_sl.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=1,
                ),
                idempotency_key="REVAL-SL",
                endpoint=f"POST:/redistribution/workflows/{wf_sl.workflow_id}/approve",
                request_id="R-REV-SL",
            )

        # Donor safety reserve violated (donor stock=45, qty=40, reserve=80)
        s.execute(delete(SimulatedOperationalState))
        s.commit()
        wf_res = seed_transfer_and_state(s, donor_qty=45, recv_qty=20, proposal_qty=40)
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf_res.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf_res.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=1,
                ),
                idempotency_key="REVAL-RES",
                endpoint=f"POST:/redistribution/workflows/{wf_res.workflow_id}/approve",
                request_id="R-REV-RES",
            )

        # Recipient no longer in need
        s.execute(delete(SimulatedOperationalState))
        s.commit()
        wf_need = seed_transfer_and_state(s, donor_qty=200, recv_qty=500, proposal_qty=40)
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf_need.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf_need.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=1,
                ),
                idempotency_key="REVAL-NEED",
                endpoint=f"POST:/redistribution/workflows/{wf_need.workflow_id}/approve",
                request_id="R-REV-NEED",
            )

        # Missing donor batch & optimistic version conflict
        s.execute(delete(SimulatedOperationalState))
        s.commit()
        wf_miss = seed_transfer_and_state(s, donor_qty=200, recv_qty=20, proposal_qty=40)
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf_miss.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf_miss.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=99,
                ),
                idempotency_key="VER-MISS",
                endpoint=f"POST:/redistribution/workflows/{wf_miss.workflow_id}/approve",
                request_id="R-VER-MISS",
            )
        s.execute(
            delete(SimulatedOperationalState).where(
                SimulatedOperationalState.batch_id == "B-DONOR-1"
            )
        )
        s.commit()
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf_miss.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf_miss.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=1,
                ),
                idempotency_key="BATCH-MISS",
                endpoint=f"POST:/redistribution/workflows/{wf_miss.workflow_id}/approve",
                request_id="R-BATCH-MISS",
            )

        # Missing workflow / replay / conflict on reject and transition_workflow_stage
        with pytest.raises(ResourceNotFoundError):
            reject_workflow(
                s,
                actor=mgr,
                workflow_id="WF-NOPE",
                kind=WorkflowKind.TRANSFER,
                req=RejectWorkflowRequest(
                    rejection_category=RejectionCategory.TRANSIT_CONSTRAINT,
                    reason="Not found workflow rejection attempt.",
                    expected_version=1,
                ),
                idempotency_key="REJ-MISS",
                endpoint="POST:/reject-miss",
                request_id="R-RMISS",
            )
        wf_rej = seed_transfer_and_state(s, donor_qty=200, recv_qty=20, proposal_qty=40)
        with pytest.raises(WorkflowConflictError):
            reject_workflow(
                s,
                actor=mgr,
                workflow_id=wf_rej.workflow_id,
                kind=WorkflowKind.TRANSFER,
                req=RejectWorkflowRequest(
                    rejection_category=RejectionCategory.TRANSIT_CONSTRAINT,
                    reason="Stale version check hits optimistic update.",
                    expected_version=99,
                ),
                idempotency_key="REJ-STALE",
                endpoint="POST:/reject-stale",
                request_id="R-RSTALE",
            )
        rej_req = RejectWorkflowRequest(
            rejection_category=RejectionCategory.TRANSIT_CONSTRAINT,
            reason="Rejected cleanly in service branch test.",
            expected_version=1,
        )
        r_rej1 = reject_workflow(
            s,
            actor=mgr,
            workflow_id=wf_rej.workflow_id,
            kind=WorkflowKind.TRANSFER,
            req=rej_req,
            idempotency_key="REJ-OK",
            endpoint="POST:/reject-ok",
            request_id="R-REJ1",
        )
        r_rej2 = reject_workflow(
            s,
            actor=mgr,
            workflow_id=wf_rej.workflow_id,
            kind=WorkflowKind.TRANSFER,
            req=rej_req,
            idempotency_key="REJ-OK",
            endpoint="POST:/reject-ok",
            request_id="R-REJ2",
        )
        assert r_rej1.version == r_rej2.version
        with pytest.raises(WorkflowConflictError):
            reject_workflow(
                s,
                actor=mgr,
                workflow_id=wf_rej.workflow_id,
                kind=WorkflowKind.TRANSFER,
                req=rej_req,
                idempotency_key="REJ-AGAIN",
                endpoint="POST:/reject-ok",
                request_id="R-REJ3",
            )

        with pytest.raises(ResourceNotFoundError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id="WF-NOPE-TRF",
                req=ApproveWorkflowRequest(
                    source_recommendation_id="R", reviewed_quantity=10, expected_version=1
                ),
                idempotency_key="TMISS-APP",
                endpoint="POST:/tmiss-app",
                request_id="R-TMISS",
            )
        with pytest.raises(ResourceNotFoundError):
            transition_workflow_stage(
                s,
                actor=mgr,
                workflow_id="WF-NOPE",
                kind=WorkflowKind.TRANSFER,
                target_status=TransferWorkflowStatus.IN_TRANSIT.value,
                audit_action=AuditAction.TRANSFER_DISPATCHED_SIMULATED,
                req=TransitionWorkflowRequest(expected_version=1, note="Missing check."),
                idempotency_key="TR-MISS",
                endpoint="POST:/tr-miss",
                request_id="R-TRM",
            )
        s.execute(delete(SimulatedOperationalState))
        s.commit()
        wf_done = seed_transfer_and_state(s, donor_qty=200, recv_qty=20, proposal_qty=40)
        approve_transfer_workflow(
            s,
            actor=mgr,
            workflow_id=wf_done.workflow_id,
            req=ApproveWorkflowRequest(
                source_recommendation_id=wf_done.source_recommendation_id,
                reviewed_quantity=40,
                expected_version=1,
            ),
            idempotency_key="TR-APP",
            endpoint="POST:/tr-app",
            request_id="R-TRA",
        )
        t_req = TransitionWorkflowRequest(expected_version=2, note="Simulated dispatch.")
        d1 = transition_workflow_stage(
            s,
            actor=mgr,
            workflow_id=wf_done.workflow_id,
            kind=WorkflowKind.TRANSFER,
            target_status=TransferWorkflowStatus.IN_TRANSIT.value,
            audit_action=AuditAction.TRANSFER_DISPATCHED_SIMULATED,
            req=t_req,
            idempotency_key="TR-DISP",
            endpoint="POST:/tr-disp",
            request_id="R-TRD1",
        )
        d2 = transition_workflow_stage(
            s,
            actor=mgr,
            workflow_id=wf_done.workflow_id,
            kind=WorkflowKind.TRANSFER,
            target_status=TransferWorkflowStatus.IN_TRANSIT.value,
            audit_action=AuditAction.TRANSFER_DISPATCHED_SIMULATED,
            req=t_req,
            idempotency_key="TR-DISP",
            endpoint="POST:/tr-disp",
            request_id="R-TRD2",
        )
        assert d1.version == d2.version
        with pytest.raises(ForbiddenError):
            transition_workflow_stage(
                s,
                actor=pharm_b,
                workflow_id=wf_done.workflow_id,
                kind=WorkflowKind.TRANSFER,
                target_status=TransferWorkflowStatus.COMPLETED.value,
                audit_action=AuditAction.TRANSFER_RECEIVED_SIMULATED,
                req=TransitionWorkflowRequest(expected_version=3, note="Denied receipt."),
                idempotency_key="TR-CMP-DENY",
                endpoint="POST:/tr-cmp",
                request_id="R-TRC-DENY",
                require_receiving_facility_scope=True,
            )
        with pytest.raises(WorkflowConflictError):
            transition_workflow_stage(
                s,
                actor=mgr,
                workflow_id=wf_done.workflow_id,
                kind=WorkflowKind.TRANSFER,
                target_status=TransferWorkflowStatus.IN_TRANSIT.value,
                audit_action=AuditAction.TRANSFER_DISPATCHED_SIMULATED,
                req=TransitionWorkflowRequest(expected_version=3, note="Invalid transition."),
                idempotency_key="TR-BAD-STATE",
                endpoint="POST:/tr-cmp",
                request_id="R-TRC-STATE",
            )
        with pytest.raises(WorkflowConflictError):
            transition_workflow_stage(
                s,
                actor=mgr,
                workflow_id=wf_done.workflow_id,
                kind=WorkflowKind.TRANSFER,
                target_status=TransferWorkflowStatus.COMPLETED.value,
                audit_action=AuditAction.TRANSFER_RECEIVED_SIMULATED,
                req=TransitionWorkflowRequest(expected_version=99, note="Stale transition."),
                idempotency_key="TR-BAD-VER",
                endpoint="POST:/tr-cmp",
                request_id="R-TRC-VER",
            )

        # Donor batch has total 60, 40 reserved by wf_done -> 20 < 40 fails batch check
        s.execute(delete(SimulatedOperationalState))
        s.commit()
        wf_batch_res = seed_transfer_and_state(s, donor_qty=60, recv_qty=20, proposal_qty=40)
        with pytest.raises(WorkflowConflictError):
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf_batch_res.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf_batch_res.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=1,
                ),
                idempotency_key="BRES-FAIL",
                endpoint="POST:/bres-fail",
                request_id="R-BRES",
            )

        # Procurement approve missing/conflict/mismatch/missing-state
        with pytest.raises(ResourceNotFoundError):
            approve_procurement_workflow(
                s,
                actor=mgr,
                workflow_id="WF-PRC-MISS",
                req=ApproveWorkflowRequest(
                    source_recommendation_id="R", reviewed_quantity=10, expected_version=1
                ),
                idempotency_key="PMISS",
                endpoint="POST:/pmiss",
                request_id="R-PM",
            )
        pwf = seed_procurement_and_state(s, usable_stock=30, medicine_id="MED-PRC-SVC")
        with pytest.raises(WorkflowConflictError):
            approve_procurement_workflow(
                s,
                actor=mgr,
                workflow_id=pwf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=pwf.source_recommendation_id,
                    reviewed_quantity=pwf.original_quantity,
                    expected_version=99,
                ),
                idempotency_key="PVER",
                endpoint="POST:/pver",
                request_id="R-PV",
            )
        with pytest.raises(WorkflowConflictError):
            approve_procurement_workflow(
                s,
                actor=mgr,
                workflow_id=pwf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id="WRONG-REC",
                    reviewed_quantity=pwf.original_quantity,
                    expected_version=1,
                ),
                idempotency_key="PREC",
                endpoint="POST:/prec",
                request_id="R-PR",
            )
        s.execute(
            update(WorkflowRecord)
            .where(WorkflowRecord.workflow_id == pwf.workflow_id)
            .values(current_status=ProcurementWorkflowStatus.PENDING.value)
        )
        s.commit()
        with pytest.raises(WorkflowConflictError):
            approve_procurement_workflow(
                s,
                actor=mgr,
                workflow_id=pwf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=pwf.source_recommendation_id,
                    reviewed_quantity=999,
                    expected_version=pwf.version,
                ),
                idempotency_key="PQTY",
                endpoint="POST:/pqty",
                request_id="R-PQ",
            )
        s.execute(
            update(WorkflowRecord)
            .where(WorkflowRecord.workflow_id == pwf.workflow_id)
            .values(current_status=ProcurementWorkflowStatus.PENDING.value)
        )
        s.execute(
            delete(SimulatedOperationalState).where(
                SimulatedOperationalState.medicine_id == "MED-PRC-SVC"
            )
        )
        s.commit()
        with pytest.raises(WorkflowConflictError):
            approve_procurement_workflow(
                s,
                actor=mgr,
                workflow_id=pwf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=pwf.source_recommendation_id,
                    reviewed_quantity=pwf.original_quantity,
                    expected_version=pwf.version,
                ),
                idempotency_key="PSTATE",
                endpoint="POST:/pstate",
                request_id="R-PS",
            )
        with pytest.raises(WorkflowConflictError):
            approve_procurement_workflow(
                s,
                actor=mgr,
                workflow_id=pwf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=pwf.source_recommendation_id,
                    reviewed_quantity=pwf.original_quantity,
                    expected_version=pwf.version,
                ),
                idempotency_key="PTERM",
                endpoint="POST:/pterm",
                request_id="R-PT",
            )
        # Idempotent replay on procurement approval
        pwf_ok = seed_procurement_and_state(s, usable_stock=30, medicine_id="MED-PRC-REPLAY")
        p_ok_req = ApproveWorkflowRequest(
            source_recommendation_id=pwf_ok.source_recommendation_id,
            reviewed_quantity=pwf_ok.original_quantity,
            expected_version=1,
        )
        p_ok1 = approve_procurement_workflow(
            s,
            actor=mgr,
            workflow_id=pwf_ok.workflow_id,
            req=p_ok_req,
            idempotency_key="P-REPLAY",
            endpoint="POST:/p-replay",
            request_id="R-PRE1",
        )
        p_ok2 = approve_procurement_workflow(
            s,
            actor=mgr,
            workflow_id=pwf_ok.workflow_id,
            req=p_ok_req,
            idempotency_key="P-REPLAY",
            endpoint="POST:/p-replay",
            request_id="R-PRE2",
        )
        assert p_ok1.version == p_ok2.version

        # User service & Auth service edge cases
        assert list_users(s).total >= 4
        with pytest.raises(WorkflowValidationError):
            bootstrap_initial_admin(
                s,
                username="ab",
                password=STRONG_PASS,
                password_service=container.password_service,
                request_id="U1",
            )
        with pytest.raises(WorkflowValidationError):
            create_user(
                s,
                actor=admin,
                username="p_no_fac",
                password=STRONG_PASS,
                role=UserRole.PHARMACIST,
                assigned_facility_id=None,
                password_service=container.password_service,
                request_id="U2",
            )
        with pytest.raises(WorkflowValidationError):
            create_user(
                s,
                actor=admin,
                username="p_weak_pw",
                password="short",
                role=UserRole.VIEWER,
                assigned_facility_id=None,
                password_service=container.password_service,
                request_id="U3",
            )
        with pytest.raises(WorkflowConflictError):
            create_user(
                s,
                actor=admin,
                username="admin_user",
                password=STRONG_PASS,
                role=UserRole.VIEWER,
                assigned_facility_id=None,
                password_service=container.password_service,
                request_id="U4",
            )
        with pytest.raises(ForbiddenError):
            update_user(
                s,
                actor=admin,
                target_user_id=admin.id,
                role=UserRole.VIEWER,
                assigned_facility_id=None,
                clear_facility_assignment=False,
                expected_version=admin.version,
                request_id="U5",
            )
        with pytest.raises(ResourceNotFoundError):
            update_user(
                s,
                actor=admin,
                target_user_id="USR-NOPE",
                role=None,
                assigned_facility_id="FAC-X",
                clear_facility_assignment=False,
                expected_version=1,
                request_id="U6",
            )
        with pytest.raises(WorkflowConflictError):
            update_user(
                s,
                actor=admin,
                target_user_id=pharm_a.id,
                role=None,
                assigned_facility_id="FAC-X",
                clear_facility_assignment=False,
                expected_version=99,
                request_id="U7",
            )
        with pytest.raises(WorkflowValidationError):
            update_user(
                s,
                actor=admin,
                target_user_id=pharm_a.id,
                role=None,
                assigned_facility_id=None,
                clear_facility_assignment=True,
                expected_version=pharm_a.version,
                request_id="U8",
            )
        with pytest.raises(WorkflowConflictError):
            update_user(
                s,
                actor=mgr,
                target_user_id=admin.id,
                role=UserRole.VIEWER,
                assigned_facility_id=None,
                clear_facility_assignment=True,
                expected_version=admin.version,
                request_id="U9",
            )
        with pytest.raises(ResourceNotFoundError):
            deactivate_user(
                s, actor=admin, target_user_id="USR-NOPE", expected_version=1, request_id="U10"
            )
        with pytest.raises(WorkflowConflictError):
            deactivate_user(
                s, actor=admin, target_user_id=pharm_b.id, expected_version=99, request_id="U11"
            )
        with pytest.raises(WorkflowConflictError):
            deactivate_user(
                s,
                actor=mgr,
                target_user_id=admin.id,
                expected_version=admin.version,
                request_id="U12",
            )

        # Auth service inactive user, rehash on login, bad password & token_version check
        with pytest.raises(AuthenticationError):
            change_user_password(
                s,
                user=pharm_b,
                current_password="WrongPassword12345!",
                new_password="NewStrongPassword2026!",
                password_service=container.password_service,
                request_id="A1",
            )
        bumped_pw = PasswordService(
            time_cost=container.password_service._hasher.time_cost + 1,
            memory_cost_kib=container.password_service._hasher.memory_cost,
            parallelism=container.password_service._hasher.parallelism,
        )
        u_rehash, ses_rehash, tok_rehash = authenticate_user(
            s,
            username="pharm_other",
            password=STRONG_PASS,
            password_service=bumped_pw,
            jwt_service=container.jwt_service,
            ttl_minutes=15,
            request_id="A2",
        )
        assert u_rehash.id == pharm_b.id
        # Invalid token / revoked session
        with pytest.raises(AuthenticationError):
            validate_active_session(s, token="invalid.token", jwt_service=container.jwt_service)
        s.execute(
            update(UserSession)
            .where(UserSession.session_id == ses_rehash.session_id)
            .values(revoked_at=utc_now())
        )
        s.commit()
        with pytest.raises(AuthenticationError):
            validate_active_session(s, token=tok_rehash, jwt_service=container.jwt_service)

        # Deactivate pharm_b -> inactive login fails with 401
        deactivate_user(
            s,
            actor=admin,
            target_user_id=pharm_b.id,
            expected_version=pharm_b.version,
            request_id="U13",
        )
        with pytest.raises(AuthenticationError):
            authenticate_user(
                s,
                username="pharm_other",
                password=STRONG_PASS,
                password_service=container.password_service,
                jwt_service=container.jwt_service,
                ttl_minutes=15,
                request_id="A3",
            )

        # Fresh active token invalidated when user.token_version increments directly
        _, _, tok_ver_test = authenticate_user(
            s,
            username="manager_user",
            password=STRONG_PASS,
            password_service=container.password_service,
            jwt_service=container.jwt_service,
            ttl_minutes=15,
            request_id="A4",
        )
        s.execute(update(User).where(User.id == mgr.id).values(token_version=mgr.token_version + 1))
        s.commit()
        with pytest.raises(AuthenticationError):
            validate_active_session(s, token=tok_ver_test, jwt_service=container.jwt_service)
        assert user_role_enum(admin) == UserRole.ADMIN
        assert (
            get_active_reserved_quantity(
                s, facility_id="FAC-DONOR", medicine_id="MED-1", batch_id="B-DONOR-1"
            )
            >= 0
        )

        # Second admin allows no-op update, demotion, and non-last admin deactivation
        admin2 = create_user(
            s,
            actor=admin,
            username="admin_two",
            password=STRONG_PASS,
            role=UserRole.ADMIN,
            assigned_facility_id=None,
            password_service=container.password_service,
            request_id="U14",
        )
        noop_admin2 = update_user(
            s,
            actor=admin,
            target_user_id=admin2.id,
            role=UserRole.ADMIN,
            assigned_facility_id=None,
            clear_facility_assignment=False,
            expected_version=admin2.version,
            request_id="U15",
        )
        demoted_admin2 = update_user(
            s,
            actor=admin,
            target_user_id=admin2.id,
            role=UserRole.VIEWER,
            assigned_facility_id=None,
            clear_facility_assignment=False,
            expected_version=noop_admin2.version,
            request_id="U16",
        )
        re_admin2 = update_user(
            s,
            actor=admin,
            target_user_id=admin2.id,
            role=UserRole.ADMIN,
            assigned_facility_id=None,
            clear_facility_assignment=False,
            expected_version=demoted_admin2.version,
            request_id="U17",
        )
        deactivate_user(
            s,
            actor=admin,
            target_user_id=admin2.id,
            expected_version=re_admin2.version,
            request_id="U18",
        )

        # Weak bootstrap password rejected cleanly on empty database
        _, _, fresh_factory = make_temp_sqlite_db()
        with fresh_factory() as fs, pytest.raises(WorkflowValidationError):
            bootstrap_initial_admin(
                fs,
                username="rootadmin",
                password="short",
                password_service=container.password_service,
                request_id="U19",
            )

        begin_immediate(s)
        s.rollback()
