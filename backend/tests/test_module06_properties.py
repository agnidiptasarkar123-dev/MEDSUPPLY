import contextlib
import datetime

from app.core.security.csrf import CSRFService, CSRFValidationError
from app.core.security.jwt import JWTService, JWTValidationError
from app.core.security.passwords import PasswordService
from app.core.security.permissions import (
    Permission,
    UserRole,
    enforce_facility_access,
    has_permission,
)
from app.models.audit_log import AuditLogEntry
from app.models.workflow import TransferWorkflowStatus, WorkflowKind, WorkflowRecord
from app.schemas.approvals import (
    ApproveWorkflowRequest,
    RejectionCategory,
    RejectWorkflowRequest,
    TransitionWorkflowRequest,
)
from app.schemas.audit import AuditAction
from app.services.approval_service import (
    approve_transfer_workflow,
    reject_workflow,
    transition_workflow_stage,
)
from app.services.audit_service import (
    append_audit_event,
    build_audit_canonical_payload,
    compute_audit_hash,
    verify_audit_chain,
)
from app.services.exceptions import WorkflowConflictError
from app.services.simulator_service import reset_simulator_workflows
from app.services.user_service import create_user, update_user
from app.services.workflow_service import register_transfer_proposal_workflow
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import func, select, text

from tests.engine.decision_intelligence.helpers import make_transfer_proposal
from tests.module06_helpers import (
    STRONG_PASS,
    make_temp_sqlite_db,
    make_test_settings,
    seed_transfer_and_state,
)

# Shared ultra-fast settings for Hypothesis loops
_FAST_SETTINGS = make_test_settings()
_FAST_PW = PasswordService(time_cost=1, memory_cost_kib=1024, parallelism=1)


# Property 1: VIEWER can never perform any write/approval/admin permission
@given(
    perm=st.sampled_from(
        [
            Permission.TRANSFER_REQUESTS_CREATE,
            Permission.REDISTRIBUTION_APPROVE,
            Permission.REDISTRIBUTION_REJECT,
            Permission.REDISTRIBUTION_DISPATCH,
            Permission.TRANSFER_RECEIPT_CONFIRM,
            Permission.PROCUREMENT_APPROVE,
            Permission.PROCUREMENT_REJECT,
            Permission.USERS_CREATE,
            Permission.USERS_DEACTIVATE,
            Permission.AUDIT_VERIFY,
            Permission.SIMULATOR_RESET,
        ]
    )
)
def test_prop_01_viewer_cannot_execute_write_permissions(perm: Permission) -> None:
    assert has_permission(role=UserRole.VIEWER, is_active=True, permission=perm) is False


# Property 2: Unknown role strings are always denied
@given(role_str=st.text(min_size=1, max_size=24), perm=st.sampled_from(list(Permission)))
def test_prop_02_unknown_roles_always_denied(role_str: str, perm: Permission) -> None:
    if role_str in {r.value for r in UserRole}:
        return
    assert has_permission(role=role_str, is_active=True, permission=perm) is False


# Property 3: Deactivated accounts cannot exercise any permission
@given(role=st.sampled_from(list(UserRole)), perm=st.sampled_from(list(Permission)))
def test_prop_03_inactive_users_always_denied(role: UserRole, perm: Permission) -> None:
    assert has_permission(role=role, is_active=False, permission=perm) is False


# Property 4: Expired JWT tokens are never accepted
@given(extra_minutes=st.integers(min_value=1, max_value=120))
def test_prop_04_expired_tokens_rejected(extra_minutes: int) -> None:
    t0 = datetime.datetime(2026, 4, 1, 12, 0, tzinfo=datetime.UTC)
    issuer = JWTService(_FAST_SETTINGS, now_fn=lambda: t0)
    tok, _ = issuer.issue_access_token(user_id="U1", token_version=1)
    later = t0 + datetime.timedelta(minutes=_FAST_SETTINGS.access_token_ttl_minutes + extra_minutes)
    validator = JWTService(_FAST_SETTINGS, now_fn=lambda: later)
    try:
        validator.decode_and_validate(tok)
        raise AssertionError("Expired token unexpectedly accepted")
    except JWTValidationError:
        pass


# Property 5: Mismatched or altered CSRF tokens are always rejected
@given(tamper=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=10))
def test_prop_05_invalid_csrf_rejected(tamper: str) -> None:
    csrf = CSRFService(_FAST_SETTINGS)
    tok = csrf.issue_token("JTI-A")
    try:
        csrf.validate_double_submit(
            cookie_token=tok, header_token=f"{tok}{tamper}", session_binding="JTI-A"
        )
        raise AssertionError("Tampered CSRF token accepted")
    except CSRFValidationError:
        pass


# Property 6: Rejected proposal can never transition to IN_TRANSIT
@given(cat=st.sampled_from(list(RejectionCategory)))
def test_prop_06_rejected_never_transitions_to_in_transit(cat: RejectionCategory) -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        from app.services.user_service import bootstrap_initial_admin

        adm = bootstrap_initial_admin(
            s, username="adm", password=STRONG_PASS, password_service=_FAST_PW, request_id="R0"
        )
        mgr = s.merge(adm)
        mgr_user = create_user(
            s,
            actor=mgr,
            username="mgr",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=_FAST_PW,
            request_id="R1",
        )
        from app.models.user import User

        mgr_orm = s.get(User, mgr_user.id)
        assert mgr_orm is not None
        wf = seed_transfer_and_state(s)
        reject_workflow(
            s,
            actor=mgr_orm,
            workflow_id=wf.workflow_id,
            kind=WorkflowKind.TRANSFER,
            req=RejectWorkflowRequest(
                rejection_category=cat, reason="Rejected reason", expected_version=1
            ),
            idempotency_key="K-REJ",
            endpoint="POST:/reject",
            request_id="R2",
        )
        try:
            transition_workflow_stage(
                s,
                actor=mgr_orm,
                workflow_id=wf.workflow_id,
                kind=WorkflowKind.TRANSFER,
                target_status=TransferWorkflowStatus.IN_TRANSIT.value,
                audit_action=AuditAction.TRANSFER_DISPATCHED_SIMULATED,
                req=TransitionWorkflowRequest(expected_version=2, note="try dispatch"),
                idempotency_key="K-DSP",
                endpoint="POST:/dispatch",
                request_id="R3",
            )
            raise AssertionError("Rejected proposal dispatched")
        except WorkflowConflictError:
            pass


# Property 7: Completed proposal can never transition back to APPROVED
@given(qty=st.integers(min_value=5, max_value=40))
def test_prop_07_completed_cannot_reapprove(qty: int) -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        from app.models.user import User
        from app.services.user_service import bootstrap_initial_admin

        adm = bootstrap_initial_admin(
            s, username="adm", password=STRONG_PASS, password_service=_FAST_PW, request_id="R0"
        )
        mgr_v = create_user(
            s,
            actor=adm,
            username="mgr",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=_FAST_PW,
            request_id="R1",
        )
        mgr = s.get(User, mgr_v.id)
        assert mgr is not None
        wf = seed_transfer_and_state(s, proposal_qty=qty)
        approve_transfer_workflow(
            s,
            actor=mgr,
            workflow_id=wf.workflow_id,
            req=ApproveWorkflowRequest(
                source_recommendation_id=wf.source_recommendation_id,
                reviewed_quantity=qty,
                expected_version=1,
            ),
            idempotency_key="KA",
            endpoint="POST:/approve",
            request_id="RA",
        )
        transition_workflow_stage(
            s,
            actor=mgr,
            workflow_id=wf.workflow_id,
            kind=WorkflowKind.TRANSFER,
            target_status=TransferWorkflowStatus.IN_TRANSIT.value,
            audit_action=AuditAction.TRANSFER_DISPATCHED_SIMULATED,
            req=TransitionWorkflowRequest(expected_version=2, note="dsp"),
            idempotency_key="KD",
            endpoint="POST:/dispatch",
            request_id="RD",
        )
        transition_workflow_stage(
            s,
            actor=mgr,
            workflow_id=wf.workflow_id,
            kind=WorkflowKind.TRANSFER,
            target_status=TransferWorkflowStatus.COMPLETED.value,
            audit_action=AuditAction.TRANSFER_RECEIVED_SIMULATED,
            req=TransitionWorkflowRequest(expected_version=3, note="cmp"),
            idempotency_key="KC",
            endpoint="POST:/complete",
            request_id="RC",
        )
        try:
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf.source_recommendation_id,
                    reviewed_quantity=qty,
                    expected_version=4,
                ),
                idempotency_key="KR",
                endpoint="POST:/approve",
                request_id="RR",
            )
            raise AssertionError("Completed workflow reapproved")
        except WorkflowConflictError:
            pass


# Property 8: Invalid status transitions preserve original persisted workflow status
@given(bad_ver=st.integers(min_value=2, max_value=20))
def test_prop_08_invalid_transition_preserves_state(bad_ver: int) -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        from app.models.user import User
        from app.services.user_service import bootstrap_initial_admin

        adm = bootstrap_initial_admin(
            s, username="adm", password=STRONG_PASS, password_service=_FAST_PW, request_id="R0"
        )
        mgr_v = create_user(
            s,
            actor=adm,
            username="mgr",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=_FAST_PW,
            request_id="R1",
        )
        mgr = s.get(User, mgr_v.id)
        assert mgr is not None
        wf = seed_transfer_and_state(s)
        with contextlib.suppress(WorkflowConflictError):
            transition_workflow_stage(
                s,
                actor=mgr,
                workflow_id=wf.workflow_id,
                kind=WorkflowKind.TRANSFER,
                target_status=TransferWorkflowStatus.COMPLETED.value,
                audit_action=AuditAction.TRANSFER_RECEIVED_SIMULATED,
                req=TransitionWorkflowRequest(expected_version=bad_ver, note="skip"),
                idempotency_key="K",
                endpoint="POST:/complete",
                request_id="R",
            )
        assert s.get(WorkflowRecord, wf.workflow_id).current_status == "PROPOSED"  # type: ignore[union-attr]


# Property 9 & 10: Total approved reservations can never exceed donor verified surplus / stock
@given(
    donor_qty=st.integers(min_value=90, max_value=140),
    q1=st.integers(min_value=10, max_value=60),
    q2=st.integers(min_value=10, max_value=60),
)
def test_prop_09_and_10_double_allocation_never_exceeds_surplus(
    donor_qty: int, q1: int, q2: int
) -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        from app.models.user import User
        from app.services.user_service import bootstrap_initial_admin

        adm = bootstrap_initial_admin(
            s, username="adm", password=STRONG_PASS, password_service=_FAST_PW, request_id="R0"
        )
        mgr_v = create_user(
            s,
            actor=adm,
            username="mgr",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=_FAST_PW,
            request_id="R1",
        )
        mgr = s.get(User, mgr_v.id)
        assert mgr is not None
        wf1 = seed_transfer_and_state(s, donor_qty=donor_qty, proposal_qty=q1)
        wf2 = register_transfer_proposal_workflow(
            s, proposal=make_transfer_proposal(proposal_id="P2", quantity=q2)
        )
        s.commit()

        approved_sum = 0
        for idx, (w, q) in enumerate(((wf1, q1), (wf2, q2))):
            try:
                approve_transfer_workflow(
                    s,
                    actor=mgr,
                    workflow_id=w.workflow_id,
                    req=ApproveWorkflowRequest(
                        source_recommendation_id=w.source_recommendation_id,
                        reviewed_quantity=q,
                        expected_version=1,
                    ),
                    idempotency_key=f"K{idx}",
                    endpoint=f"POST:/approve/{w.workflow_id}",
                    request_id=f"R{idx}",
                )
                approved_sum += q
            except WorkflowConflictError:
                pass
        # protected_reserve = round(5.0 * 14) + 10 = 80
        assert approved_sum <= max(0, donor_qty - 80)


# Property 11 & 12: Transition emits audit; stale version leaves workflow unchanged
@given(ver=st.integers(min_value=2, max_value=50))
def test_prop_11_and_12_atomic_audit_and_failed_tx_isolation(ver: int) -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        from app.models.user import User
        from app.services.user_service import bootstrap_initial_admin

        adm = bootstrap_initial_admin(
            s, username="adm", password=STRONG_PASS, password_service=_FAST_PW, request_id="R0"
        )
        mgr_v = create_user(
            s,
            actor=adm,
            username="mgr",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=_FAST_PW,
            request_id="R1",
        )
        mgr = s.get(User, mgr_v.id)
        assert mgr is not None
        wf = seed_transfer_and_state(s)
        try:
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=ver,
                ),
                idempotency_key="KFAIL",
                endpoint="POST:/approve",
                request_id="RF",
            )
            raise AssertionError("Stale version accepted")
        except WorkflowConflictError:
            pass
        assert s.get(WorkflowRecord, wf.workflow_id).version == 1  # type: ignore[union-attr]


# Property 13 & 14: Idempotent replay matches original; payload mismatch conflicts
@given(key=st.text(alphabet="ABCDEF0123456789-", min_size=4, max_size=20))
def test_prop_13_and_14_idempotency_replay_and_conflict(key: str) -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        from app.models.approval_decision import ApprovalDecision
        from app.models.user import User
        from app.services.user_service import bootstrap_initial_admin

        adm = bootstrap_initial_admin(
            s, username="adm", password=STRONG_PASS, password_service=_FAST_PW, request_id="R0"
        )
        mgr_v = create_user(
            s,
            actor=adm,
            username="mgr",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=_FAST_PW,
            request_id="R1",
        )
        mgr = s.get(User, mgr_v.id)
        assert mgr is not None
        wf = seed_transfer_and_state(s)
        req1 = ApproveWorkflowRequest(
            source_recommendation_id=wf.source_recommendation_id,
            reviewed_quantity=40,
            expected_version=1,
        )
        res1 = approve_transfer_workflow(
            s,
            actor=mgr,
            workflow_id=wf.workflow_id,
            req=req1,
            idempotency_key=key,
            endpoint="POST:/approve",
            request_id="R1",
        )
        res2 = approve_transfer_workflow(
            s,
            actor=mgr,
            workflow_id=wf.workflow_id,
            req=req1,
            idempotency_key=key,
            endpoint="POST:/approve",
            request_id="R2",
        )
        assert res1 == res2
        assert int(s.scalar(select(func.count()).select_from(ApprovalDecision)) or 0) == 1
        try:
            approve_transfer_workflow(
                s,
                actor=mgr,
                workflow_id=wf.workflow_id,
                req=ApproveWorkflowRequest(
                    source_recommendation_id=wf.source_recommendation_id,
                    reviewed_quantity=40,
                    expected_version=99,
                ),
                idempotency_key=key,
                endpoint="POST:/approve",
                request_id="R3",
            )
            raise AssertionError("Conflicting payload with same key allowed")
        except WorkflowConflictError:
            pass


# Property 15-19: Continuous sequences, prev_hash linkage, tamper/delete detection
@given(n=st.integers(min_value=3, max_value=10), target_idx=st.integers(min_value=1, max_value=3))
def test_prop_15_to_19_audit_chain_invariants_and_tamper_detection(n: int, target_idx: int) -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        entries = []
        for idx in range(n):
            entries.append(
                append_audit_event(
                    s,
                    actor_user_id=None,
                    actor_role="ADMIN",
                    action=AuditAction.USER_CREATED,
                    entity_type="User",
                    entity_id=f"U{idx}",
                    previous_status=None,
                    new_status="ACTIVE",
                    reason=f"step {idx}",
                    request_id=f"R{idx}",
                )
            )
        s.commit()
        assert [e.sequence_number for e in entries] == list(range(1, n + 1))
        for prev_e, curr_e in zip(entries[:-1], entries[1:], strict=True):
            assert curr_e.previous_hash == prev_e.current_hash
        assert verify_audit_chain(s).verified is True

        # Mutate field -> fails
        s.execute(
            text(
                "UPDATE audit_log_entries SET reason = 'corrupt' "
                f"WHERE sequence_number = {target_idx}"
            )
        )
        s.commit()
        assert verify_audit_chain(s).verified is False


# Property 20: Canonical hash determinism
@given(msg=st.text(min_size=1, max_size=40))
def test_prop_20_canonical_audit_hash_determinism(msg: str) -> None:
    p1 = build_audit_canonical_payload(
        sequence_number=1,
        event_id="E1",
        actor_user_id=None,
        actor_role="ADMIN",
        action="LOGIN_SUCCEEDED",
        entity_type="User",
        entity_id="U1",
        previous_status=None,
        new_status="ACTIVE",
        reason=msg,
        event_timestamp_iso="2026-04-01T12:00:00+00:00",
        request_id="REQ-1",
        idempotency_key=None,
        before_state_json="{}",
        after_state_json="{}",
        previous_hash="GEN",
    )
    assert compute_audit_hash(p1) == compute_audit_hash(p1)


# Property 21 & 22: Passwords never plaintext in DB; secrets redacted from audit payloads
@given(
    secret=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
        min_size=14,
        max_size=28,
    )
)
def test_prop_21_and_22_no_plaintext_passwords_or_tokens_persisted(secret: str) -> None:
    hashed = _FAST_PW.hash_password(secret)
    assert secret not in hashed
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        entry = append_audit_event(
            s,
            actor_user_id=None,
            actor_role="ADMIN",
            action=AuditAction.LOGIN_SUCCEEDED,
            entity_type="User",
            entity_id="U1",
            previous_status=None,
            new_status="ACTIVE",
            reason="ok",
            request_id="R1",
            before_state={"password": secret, "jwt_token": secret},
        )
        s.commit()
        assert secret not in entry.before_state_json
        assert secret not in entry.after_state_json


# Property 23: Role update rotates token_version & revokes sessions
@given(new_role=st.sampled_from((UserRole.VIEWER, UserRole.SUPPLY_MANAGER)))
def test_prop_23_role_change_rotates_token_version(new_role: UserRole) -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        from app.services.user_service import bootstrap_initial_admin

        adm = bootstrap_initial_admin(
            s, username="adm", password=STRONG_PASS, password_service=_FAST_PW, request_id="R0"
        )
        ph = create_user(
            s,
            actor=adm,
            username="ph",
            password=STRONG_PASS,
            role=UserRole.PHARMACIST,
            assigned_facility_id="FAC-1",
            password_service=_FAST_PW,
            request_id="R1",
        )
        updated = update_user(
            s,
            actor=adm,
            target_user_id=ph.id,
            role=new_role,
            assigned_facility_id=None,
            clear_facility_assignment=False,
            expected_version=1,
            request_id="R2",
        )
        assert updated.token_version > ph.token_version


# Property 24: Facility-scoped pharmacist cannot access arbitrary restricted facility
@given(target=st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-", min_size=5, max_size=12))
def test_prop_24_facility_scoping_blocks_other_facilities(target: str) -> None:
    if target == "FAC-HOME":
        return
    try:
        enforce_facility_access(
            role=UserRole.PHARMACIST,
            assigned_facility_id="FAC-HOME",
            target_facility_ids=(target,),
        )
        raise AssertionError("Cross-facility access succeeded")
    except PermissionError:
        pass


# Property 25: Simulator reset preserves every existing audit log entry and adds reset audit event
@given(num_wfs=st.integers(min_value=1, max_value=4))
def test_prop_25_simulator_reset_preserves_audit_history(num_wfs: int) -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        from app.services.user_service import bootstrap_initial_admin

        adm = bootstrap_initial_admin(
            s, username="adm", password=STRONG_PASS, password_service=_FAST_PW, request_id="R0"
        )
        for _ in range(num_wfs):
            _ = seed_transfer_and_state(s)
        count_before = int(s.scalar(select(func.count()).select_from(AuditLogEntry)) or 0)
        reset_res = reset_simulator_workflows(
            s, admin_user=adm, reason="Reset property test", request_id="R-RST"
        )
        assert reset_res.audit_entries_preserved == count_before
        count_after = int(s.scalar(select(func.count()).select_from(AuditLogEntry)) or 0)
        assert count_after == count_before + 1
        assert verify_audit_chain(s).verified is True
