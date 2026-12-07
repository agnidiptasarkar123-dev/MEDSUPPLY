import datetime
import secrets
from typing import cast

from app.api.deps import require_csrf, require_permission
from app.core.security.permissions import Permission, UserRole
from app.db.migrations.runner import run_migrations
from app.main import create_app
from app.models.registration import RegistrationStatus, UserRegistrationRequest
from app.models.user import User
from app.schemas.registrations import (
    ApproveRegistrationRequest,
    CreateRegistrationRequest,
    RejectRegistrationRequest,
    RequestMoreInfoRequest,
)
from app.services.demo_seed_service import ensure_regional_state_seeded
from app.services.exceptions import (
    ForbiddenError,
    ResourceNotFoundError,
    WorkflowConflictError,
    WorkflowValidationError,
)
from app.services.registration_service import (
    approve_registration_request,
    handle_applicant_status_or_action,
    list_registration_requests,
    reject_registration_request,
    request_more_info_for_registration,
    submit_registration_request,
)
from app.services.user_service import bootstrap_initial_admin
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from tests.module06_helpers import (
    STRONG_PASS,
    login_client,
    make_temp_sqlite_db,
    make_test_settings,
)


def _csrf_headers(csrf: str) -> dict[str, str]:
    return {"Origin": "http://testserver", "X-CSRF-Token": csrf}


def _make_seeded_client() -> tuple[TestClient, sessionmaker[Session], object]:
    _, eng, factory = make_temp_sqlite_db()
    run_migrations(eng)
    settings = make_test_settings(str(eng.url)).model_copy(
        update={
            "demo_mode": True,
            "demo_max_active_accounts": 40,
            "demo_access_rate_limit": 200,
        }
    )
    app = create_app(settings=settings, engine=eng)
    pw_svc = app.state.container.password_service
    with factory() as s:
        ensure_regional_state_seeded(s)
        bootstrap_initial_admin(
            s,
            username="admin.real@medsupply.org",
            password=STRONG_PASS,
            password_service=pw_svc,
            request_id="TEST-BOOTSTRAP-ADMIN",
        )
    return TestClient(app, base_url="http://testserver"), factory, app


def test_registration_service_all_state_transitions_and_guards() -> None:
    """Cover draft, verification, expiry, cancel, sandbox isolation, conflicts, and idempotency."""
    client, factory, app = _make_seeded_client()
    pw_svc = app.state.container.password_service  # type: ignore[attr-defined]

    # Create real admin & demo admin
    r_adm = client.post(
        "/api/v1/auth/demo-access",
        json={"role": UserRole.DEMO_ADMIN.value},
        headers={"Origin": "http://testserver"},
    )
    assert r_adm.status_code == 200
    demo_admin_uname = r_adm.json()["data"]["username"]

    with factory() as session:
        real_admin = session.query(User).filter(User.role == UserRole.ADMIN.value).first()
        assert real_admin is not None
        demo_admin = session.query(User).filter(User.username == demo_admin_uname).one()

        # Commit read transaction before helper calls begin_immediate
        session.commit()

        # 1. Pharmacist request missing facility_id -> validation error
        try:
            submit_registration_request(
                session,
                payload=CreateRegistrationRequest(
                    full_name="No Fac",
                    work_email="nofac@medsupply.org",
                    password=STRONG_PASS,
                    job_title="Pharmacist",
                    organization="Clinic",
                    requested_role=UserRole.PHARMACIST,
                    requested_facility_id="   ",
                ),
                password_service=pw_svc,
                request_id="REQ-1",
            )
            raise AssertionError("Expected FACILITY_REQUIRED_FOR_PHARMACIST")
        except WorkflowValidationError as exc:
            assert exc.code == "FACILITY_REQUIRED_FOR_PHARMACIST"

        # 2. Password policy failure
        try:
            submit_registration_request(
                session,
                payload=CreateRegistrationRequest.model_construct(
                    full_name="Weak Pw",
                    work_email="weak@medsupply.org",
                    password="short",
                    job_title="Analyst",
                    organization="Regional Ops",
                    requested_role=UserRole.VIEWER,
                ),
                password_service=pw_svc,
                request_id="REQ-2",
            )
            raise AssertionError("Expected PASSWORD_POLICY_ERROR")
        except WorkflowValidationError as exc:
            assert exc.code == "PASSWORD_POLICY_ERROR"

        # 3. Existing User account email conflict
        try:
            submit_registration_request(
                session,
                payload=CreateRegistrationRequest(
                    full_name="Existing Admin",
                    work_email=f"{real_admin.username}@dup.org"
                    if "@" not in real_admin.username
                    else real_admin.username,
                    password=STRONG_PASS,
                    job_title="Admin",
                    organization="Ops",
                    requested_role=UserRole.VIEWER,
                ),
                password_service=pw_svc,
                request_id="REQ-3",
            )
        except WorkflowConflictError:
            session.rollback()
        session.commit()

        existing_email_user = User(
            id=f"USR-{secrets.token_hex(4).upper()}",
            username="existing.staff@medsupply.org",
            password_hash=pw_svc.hash_password(STRONG_PASS),
            role=UserRole.VIEWER.value,
            is_active=True,
            token_version=1,
            version=1,
        )
        session.add(existing_email_user)
        session.commit()
        try:
            submit_registration_request(
                session,
                payload=CreateRegistrationRequest(
                    full_name="Dup User",
                    work_email="existing.staff@medsupply.org",
                    password=STRONG_PASS,
                    job_title="Analyst",
                    organization="Ops",
                    requested_role=UserRole.VIEWER,
                ),
                password_service=pw_svc,
                request_id="REQ-4",
            )
            raise AssertionError("Expected ACCOUNT_ALREADY_EXISTS")
        except WorkflowConflictError as exc:
            assert exc.code == "ACCOUNT_ALREADY_EXISTS"

        # 4. Submit as DRAFT, then SUBMIT, then duplicate pending check, then RESPOND_INFO
        draft_receipt = submit_registration_request(
            session,
            payload=CreateRegistrationRequest(
                full_name="Draft Applicant",
                work_email="draft.applicant@medsupply.org",
                password=STRONG_PASS,
                job_title="Planner",
                organization="District Depot",
                requested_role=UserRole.SUPPLY_MANAGER,
                submit_as_draft=True,
            ),
            password_service=pw_svc,
            request_id="REQ-5",
        )
        assert draft_receipt.registration.status == RegistrationStatus.DRAFT

        # Duplicate open request rejected
        try:
            submit_registration_request(
                session,
                payload=CreateRegistrationRequest(
                    full_name="Draft Applicant",
                    work_email="draft.applicant@medsupply.org",
                    password=STRONG_PASS,
                    job_title="Planner",
                    organization="District Depot",
                    requested_role=UserRole.SUPPLY_MANAGER,
                ),
                password_service=pw_svc,
                request_id="REQ-6",
            )
            raise AssertionError("Expected PENDING_REQUEST_EXISTS")
        except WorkflowConflictError as exc:
            assert exc.code == "PENDING_REQUEST_EXISTS"

        # Wrong lookup secret rejected
        try:
            handle_applicant_status_or_action(
                session,
                registration_id=draft_receipt.registration.id,
                lookup_secret="wrong-secret-key",
                action="STATUS",
                request_id="REQ-7",
            )
            raise AssertionError("Expected REGISTRATION_ACCESS_DENIED")
        except ForbiddenError as exc:
            assert exc.code == "REGISTRATION_ACCESS_DENIED"

        # STATUS action succeeds
        st_view = handle_applicant_status_or_action(
            session,
            registration_id=draft_receipt.registration.id,
            lookup_secret=draft_receipt.lookup_secret,
            action="STATUS",
            request_id="REQ-8",
        )
        assert st_view.status == RegistrationStatus.DRAFT

        # RESPOND_INFO while DRAFT fails state transition
        try:
            handle_applicant_status_or_action(
                session,
                registration_id=draft_receipt.registration.id,
                lookup_secret=draft_receipt.lookup_secret,
                action="RESPOND_INFO",
                followup_note="note here",
                request_id="REQ-9",
            )
            raise AssertionError("Expected INVALID_STATE_TRANSITION")
        except WorkflowConflictError as exc:
            assert exc.code == "INVALID_STATE_TRANSITION"

        # VERIFY_EMAIL while DRAFT fails
        try:
            handle_applicant_status_or_action(
                session,
                registration_id=draft_receipt.registration.id,
                lookup_secret=draft_receipt.lookup_secret,
                action="VERIFY_EMAIL",
                verification_code="1234",
                request_id="REQ-10",
            )
            raise AssertionError("Expected INVALID_STATE_TRANSITION")
        except WorkflowConflictError:
            pass

        # Unsupported action fails
        try:
            handle_applicant_status_or_action(
                session,
                registration_id=draft_receipt.registration.id,
                lookup_secret=draft_receipt.lookup_secret,
                action="NO_SUCH_ACTION",
                request_id="REQ-11",
            )
            raise AssertionError("Expected UNKNOWN_ACTION")
        except WorkflowValidationError as exc:
            assert exc.code == "UNKNOWN_ACTION"

        # SUBMIT promotes DRAFT -> PENDING_ADMIN_APPROVAL; second SUBMIT raises conflict
        submitted_view = handle_applicant_status_or_action(
            session,
            registration_id=draft_receipt.registration.id,
            lookup_secret=draft_receipt.lookup_secret,
            action="SUBMIT",
            request_id="REQ-12",
        )
        assert submitted_view.status == RegistrationStatus.PENDING_ADMIN_APPROVAL
        try:
            handle_applicant_status_or_action(
                session,
                registration_id=draft_receipt.registration.id,
                lookup_secret=draft_receipt.lookup_secret,
                action="SUBMIT",
                request_id="REQ-13",
            )
            raise AssertionError("Expected conflict submitting non-draft")
        except WorkflowConflictError:
            pass

        # RESPOND_INFO with too short note fails validation, valid note succeeds
        try:
            handle_applicant_status_or_action(
                session,
                registration_id=draft_receipt.registration.id,
                lookup_secret=draft_receipt.lookup_secret,
                action="RESPOND_INFO",
                followup_note="ok",
                request_id="REQ-14",
            )
            raise AssertionError("Expected FOLLOWUP_NOTE_REQUIRED")
        except WorkflowValidationError as exc:
            assert exc.code == "FOLLOWUP_NOTE_REQUIRED"

        responded_view = handle_applicant_status_or_action(
            session,
            registration_id=draft_receipt.registration.id,
            lookup_secret=draft_receipt.lookup_secret,
            action="RESPOND_INFO",
            followup_note="Verified regional cold-chain license ID #9981",
            request_id="REQ-15",
        )
        assert "cold-chain license" in (responded_view.applicant_followup_note or "")

        # 5. Email verification flow
        ev_receipt = submit_registration_request(
            session,
            payload=CreateRegistrationRequest(
                full_name="Verify User",
                work_email="verify.user@medsupply.org",
                password=STRONG_PASS,
                job_title="Analyst",
                organization="Clinic East",
                requested_role=UserRole.VIEWER,
                require_email_verification=True,
            ),
            password_service=pw_svc,
            request_id="REQ-16",
        )
        assert ev_receipt.registration.status == RegistrationStatus.EMAIL_VERIFICATION_PENDING
        assert ev_receipt.verification_code is not None
        try:
            handle_applicant_status_or_action(
                session,
                registration_id=ev_receipt.registration.id,
                lookup_secret=ev_receipt.lookup_secret,
                action="VERIFY_EMAIL",
                verification_code="WRONG-CODE",
                request_id="REQ-17",
            )
            raise AssertionError("Expected INVALID_VERIFICATION_CODE")
        except ForbiddenError as exc:
            assert exc.code == "INVALID_VERIFICATION_CODE"

        verified_view = handle_applicant_status_or_action(
            session,
            registration_id=ev_receipt.registration.id,
            lookup_secret=ev_receipt.lookup_secret,
            action="VERIFY_EMAIL",
            verification_code=ev_receipt.verification_code,
            request_id="REQ-18",
        )
        assert verified_view.status == RegistrationStatus.PENDING_ADMIN_APPROVAL
        assert verified_view.email_verified is True

        # CANCEL transitions active -> CANCELLED, second CANCEL -> INVALID_STATE_TRANSITION
        cancelled = handle_applicant_status_or_action(
            session,
            registration_id=ev_receipt.registration.id,
            lookup_secret=ev_receipt.lookup_secret,
            action="CANCEL",
            request_id="REQ-19",
        )
        assert cancelled.status == RegistrationStatus.CANCELLED
        try:
            handle_applicant_status_or_action(
                session,
                registration_id=ev_receipt.registration.id,
                lookup_secret=ev_receipt.lookup_secret,
                action="CANCEL",
                request_id="REQ-20",
            )
            raise AssertionError("Expected conflict cancelling terminal request")
        except WorkflowConflictError:
            pass

        # Expired request auto-transitions to EXPIRED
        exp_receipt = submit_registration_request(
            session,
            payload=CreateRegistrationRequest(
                full_name="Expire User",
                work_email="expire.user@medsupply.org",
                password=STRONG_PASS,
                job_title="Analyst",
                organization="Clinic West",
                requested_role=UserRole.VIEWER,
            ),
            password_service=pw_svc,
            request_id="REQ-21",
        )
        exp_row = session.get(UserRegistrationRequest, exp_receipt.registration.id)
        assert exp_row is not None
        exp_row.expires_at = datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=5)
        session.commit()
        expired_view = handle_applicant_status_or_action(
            session,
            registration_id=exp_receipt.registration.id,
            lookup_secret=exp_receipt.lookup_secret,
            action="STATUS",
            request_id="REQ-22",
        )
        assert expired_view.status == RegistrationStatus.EXPIRED

        # 6. Sandbox isolation + listing status_filter + approval/rejection/more_info guards
        real_pending_list = list_registration_requests(
            session,
            actor=real_admin,
            status_filter=RegistrationStatus.PENDING_ADMIN_APPROVAL.value,
        )
        assert any(r.id == draft_receipt.registration.id for r in real_pending_list.items)
        session.commit()

        # DEMO_ADMIN cannot approve/reject/request_more_info on production request
        try:
            approve_registration_request(
                session,
                actor=demo_admin,
                registration_id=draft_receipt.registration.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.SUPPLY_MANAGER,
                    reason="Approve attempt",
                    expected_version=responded_view.version,
                ),
                idempotency_key="IDEM-SANDBOX-1",
                request_id="REQ-23",
            )
            raise AssertionError("Expected SANDBOX_ISOLATION_VIOLATION")
        except ForbiddenError as exc:
            assert exc.code == "SANDBOX_ISOLATION_VIOLATION"
            session.rollback()

        # Real ADMIN cannot inspect sandbox registration
        sbx_reg = (
            session.query(UserRegistrationRequest)
            .filter(UserRegistrationRequest.sandbox_id == demo_admin.sandbox_id)
            .first()
        )
        assert sbx_reg is not None
        session.commit()
        try:
            approve_registration_request(
                session,
                actor=real_admin,
                registration_id=sbx_reg.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.SUPPLY_MANAGER,
                    reason="Cross sandbox",
                    expected_version=sbx_reg.version,
                ),
                idempotency_key="IDEM-CROSS-1",
                request_id="REQ-24",
            )
            raise AssertionError("Expected SANDBOX_ISOLATION_VIOLATION")
        except ForbiddenError as exc:
            assert exc.code == "SANDBOX_ISOLATION_VIOLATION"
            session.rollback()

        # DEMO_ADMIN cannot grant ADMIN
        try:
            approve_registration_request(
                session,
                actor=demo_admin,
                registration_id=sbx_reg.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.ADMIN,
                    reason="Promote attempt",
                    expected_version=sbx_reg.version,
                ),
                idempotency_key="IDEM-ROLE-1",
                request_id="REQ-25",
            )
            raise AssertionError("Expected SANDBOX_ROLE_FORBIDDEN")
        except ForbiddenError as exc:
            assert exc.code == "SANDBOX_ROLE_FORBIDDEN"

        # confirm_authorized=False -> validation error
        try:
            approve_registration_request(
                session,
                actor=real_admin,
                registration_id=draft_receipt.registration.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=False,
                    assigned_role=UserRole.VIEWER,
                    reason="Unconfirmed",
                    expected_version=responded_view.version,
                ),
                idempotency_key="IDEM-NOCONF",
                request_id="REQ-26",
            )
            raise AssertionError("Expected CONFIRMATION_REQUIRED")
        except WorkflowValidationError as exc:
            assert exc.code == "CONFIRMATION_REQUIRED"

        # Approve PHARMACIST without facility -> validation error
        try:
            approve_registration_request(
                session,
                actor=real_admin,
                registration_id=draft_receipt.registration.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.PHARMACIST,
                    assigned_facility_id=None,
                    reason="Missing fac",
                    expected_version=responded_view.version,
                ),
                idempotency_key="IDEM-NOFAC",
                request_id="REQ-27",
            )
            raise AssertionError("Expected FACILITY_REQUIRED_FOR_PHARMACIST")
        except WorkflowValidationError as exc:
            assert exc.code == "FACILITY_REQUIRED_FOR_PHARMACIST"

        # Missing registration IDs across approve/reject/more_info -> 404
        for fn in (
            lambda: approve_registration_request(
                session,
                actor=real_admin,
                registration_id="REG-MISSING",
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.VIEWER,
                    reason="Missing",
                    expected_version=1,
                ),
                idempotency_key="IDEM-MISS-1",
                request_id="REQ-28",
            ),
            lambda: reject_registration_request(
                session,
                actor=real_admin,
                registration_id="REG-MISSING",
                payload=RejectRegistrationRequest(reason="Missing", expected_version=1),
                idempotency_key="IDEM-MISS-2",
                request_id="REQ-29",
            ),
            lambda: request_more_info_for_registration(
                session,
                actor=real_admin,
                registration_id="REG-MISSING",
                payload=RequestMoreInfoRequest(prompt="Missing", expected_version=1),
                request_id="REQ-30",
            ),
        ):
            try:
                fn()
                raise AssertionError("Expected REGISTRATION_NOT_FOUND")
            except ResourceNotFoundError as exc:
                assert exc.code == "REGISTRATION_NOT_FOUND"

        # Self approval forbidden
        self_reg = UserRegistrationRequest(
            id=f"REG-{secrets.token_hex(4).upper()}",
            full_name="Self Admin",
            work_email=real_admin.username,
            requested_username=real_admin.username,
            password_hash=real_admin.password_hash,
            job_title="Admin",
            organization="Org",
            requested_role=UserRole.VIEWER.value,
            status=RegistrationStatus.PENDING_ADMIN_APPROVAL.value,
            lookup_secret_hash="hash",
            version=1,
        )
        session.add(self_reg)
        session.commit()
        try:
            approve_registration_request(
                session,
                actor=real_admin,
                registration_id=self_reg.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.VIEWER,
                    reason="Self approve",
                    expected_version=1,
                ),
                idempotency_key="IDEM-SELF-1",
                request_id="REQ-31",
            )
            raise AssertionError("Expected SELF_APPROVAL_FORBIDDEN")
        except ForbiddenError as exc:
            assert exc.code == "SELF_APPROVAL_FORBIDDEN"

        # Version conflicts + terminal state conflicts across approve/reject/more_info
        for fn in (
            lambda: approve_registration_request(
                session,
                actor=real_admin,
                registration_id=draft_receipt.registration.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.VIEWER,
                    reason="Stale version",
                    expected_version=99,
                ),
                idempotency_key="IDEM-VER-1",
                request_id="REQ-32",
            ),
            lambda: reject_registration_request(
                session,
                actor=real_admin,
                registration_id=draft_receipt.registration.id,
                payload=RejectRegistrationRequest(reason="Stale ver", expected_version=99),
                idempotency_key="IDEM-VER-2",
                request_id="REQ-33",
            ),
            lambda: request_more_info_for_registration(
                session,
                actor=real_admin,
                registration_id=draft_receipt.registration.id,
                payload=RequestMoreInfoRequest(prompt="Stale ver", expected_version=99),
                request_id="REQ-34",
            ),
        ):
            try:
                fn()
                raise AssertionError("Expected REGISTRATION_VERSION_CONFLICT")
            except WorkflowConflictError as exc:
                assert exc.code == "REGISTRATION_VERSION_CONFLICT"

        # Terminal state checks against CANCELLED request
        for fn in (
            lambda: approve_registration_request(
                session,
                actor=real_admin,
                registration_id=ev_receipt.registration.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.VIEWER,
                    reason="Already cancelled",
                    expected_version=cancelled.version,
                ),
                idempotency_key="IDEM-TERM-1",
                request_id="REQ-35",
            ),
            lambda: reject_registration_request(
                session,
                actor=real_admin,
                registration_id=ev_receipt.registration.id,
                payload=RejectRegistrationRequest(
                    reason="Already cancelled", expected_version=cancelled.version
                ),
                idempotency_key="IDEM-TERM-2",
                request_id="REQ-36",
            ),
            lambda: request_more_info_for_registration(
                session,
                actor=real_admin,
                registration_id=ev_receipt.registration.id,
                payload=RequestMoreInfoRequest(
                    prompt="Already cancelled", expected_version=cancelled.version
                ),
                request_id="REQ-37",
            ),
        ):
            try:
                fn()
                raise AssertionError("Expected INVALID_STATE_TRANSITION")
            except WorkflowConflictError as exc:
                assert exc.code == "INVALID_STATE_TRANSITION"

        # Duplicate username detected during approve
        dup_reg = UserRegistrationRequest(
            id=f"REG-{secrets.token_hex(4).upper()}",
            full_name="Dup Target",
            work_email="existing.staff@medsupply.org",
            requested_username="existing.staff@medsupply.org",
            password_hash=pw_svc.hash_password(STRONG_PASS),
            job_title="Analyst",
            organization="Org",
            requested_role=UserRole.VIEWER.value,
            status=RegistrationStatus.PENDING_ADMIN_APPROVAL.value,
            lookup_secret_hash="hash",
            version=1,
        )
        session.add(dup_reg)
        session.commit()
        try:
            approve_registration_request(
                session,
                actor=real_admin,
                registration_id=dup_reg.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.VIEWER,
                    reason="Duplicate username check",
                    expected_version=1,
                ),
                idempotency_key="IDEM-DUP-USR",
                request_id="REQ-38",
            )
            raise AssertionError("Expected DUPLICATE_USERNAME")
        except WorkflowConflictError as exc:
            assert exc.code == "DUPLICATE_USERNAME"

        # Real approval + idempotent replay + key reuse conflict
        app_payload = ApproveRegistrationRequest(
            confirm_authorized=True,
            assigned_role=UserRole.SUPPLY_MANAGER,
            reason="Verified credentials cleanly",
            expected_version=responded_view.version,
        )
        approved = approve_registration_request(
            session,
            actor=real_admin,
            registration_id=draft_receipt.registration.id,
            payload=app_payload,
            idempotency_key="IDEM-APPROVE-OK",
            request_id="REQ-39",
        )
        assert approved.status == RegistrationStatus.APPROVED
        replayed = approve_registration_request(
            session,
            actor=real_admin,
            registration_id=draft_receipt.registration.id,
            payload=app_payload,
            idempotency_key="IDEM-APPROVE-OK",
            request_id="REQ-40",
        )
        assert replayed.id == approved.id
        try:
            approve_registration_request(
                session,
                actor=real_admin,
                registration_id=draft_receipt.registration.id,
                payload=ApproveRegistrationRequest(
                    confirm_authorized=True,
                    assigned_role=UserRole.VIEWER,
                    reason="Changed payload",
                    expected_version=responded_view.version,
                ),
                idempotency_key="IDEM-APPROVE-OK",
                request_id="REQ-41",
            )
            raise AssertionError("Expected IDEMPOTENCY_KEY_REUSED")
        except WorkflowConflictError as exc:
            assert exc.code == "IDEMPOTENCY_KEY_REUSED"
            session.rollback()

        # Rejection idempotency replay + key reuse
        rej_receipt = submit_registration_request(
            session,
            payload=CreateRegistrationRequest(
                full_name="Reject Me",
                work_email="reject.me@medsupply.org",
                password=STRONG_PASS,
                job_title="Analyst",
                organization="Clinic",
                requested_role=UserRole.VIEWER,
            ),
            password_service=pw_svc,
            request_id="REQ-42",
        )
        rej_payload = RejectRegistrationRequest(
            reason="Missing regional verification",
            expected_version=rej_receipt.registration.version,
        )
        rej_view = reject_registration_request(
            session,
            actor=real_admin,
            registration_id=rej_receipt.registration.id,
            payload=rej_payload,
            idempotency_key="IDEM-REJ-OK",
            request_id="REQ-43",
        )
        assert rej_view.status == RegistrationStatus.REJECTED
        rej_replay = reject_registration_request(
            session,
            actor=real_admin,
            registration_id=rej_receipt.registration.id,
            payload=rej_payload,
            idempotency_key="IDEM-REJ-OK",
            request_id="REQ-44",
        )
        assert rej_replay.status == RegistrationStatus.REJECTED


def test_api_routes_origin_reports_revoke_sessions_and_deps() -> None:
    """Cover remaining HTTP endpoints: reports list, revoke-sessions, origin checks, and deps."""
    client, _, app = _make_seeded_client()
    app_fast = cast(object, app)

    # Register an extra route directly exercising enforce_csrf_for_writes=False in deps.py
    @app_fast.post("/api/v1/test-no-csrf-perm")  # type: ignore[attr-defined]
    def _no_csrf_route(
        _auth: object = Depends(
            require_permission(Permission.REPORTS_READ, enforce_csrf_for_writes=False)
        ),
        _explicit_csrf: object = Depends(require_csrf),
    ) -> dict[str, bool]:
        return {"ok": True}

    # Invalid Origin rejected on public endpoints
    bad_origin = {"Origin": "https://evil.example"}
    assert (
        client.post(
            "/api/v1/auth/demo-access",
            json={"role": UserRole.DEMO_VIEWER.value},
            headers=bad_origin,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/registrations",
            json={
                "full_name": "Evil Origin",
                "work_email": "evil.origin@medsupply.org",
                "password": STRONG_PASS,
                "job_title": "Analyst",
                "organization": "Org",
                "requested_role": "VIEWER",
            },
            headers=bad_origin,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/registrations/REG-NONE/applicant-action",
            json={"lookup_secret": "12345678", "action": "STATUS"},
            headers=bad_origin,
        ).status_code
        == 403
    )

    # Generate report & list reports (GET /api/v1/reports)
    r_adm = client.post(
        "/api/v1/auth/demo-access",
        json={"role": UserRole.DEMO_ADMIN.value},
        headers={"Origin": "http://testserver"},
    )
    assert r_adm.status_code == 200
    adm_data = r_adm.json()["data"]
    adm_csrf = login_client(client, adm_data["username"], adm_data["password"])

    gen = client.post(
        "/api/v1/reports/generate",
        json={"title": "Weekly Regional Brief"},
        headers=_csrf_headers(adm_csrf),
    )
    assert gen.status_code == 200
    lst = client.get("/api/v1/reports?page=1&page_size=10")
    assert lst.status_code == 200
    assert lst.json()["data"]["total"] >= 1

    # Revoke sessions on a newly created sandbox user
    created = client.post(
        "/api/v1/users",
        json={
            "username": "revokable.staff",
            "password": STRONG_PASS,
            "role": "VIEWER",
        },
        headers=_csrf_headers(adm_csrf),
    )
    assert created.status_code == 200
    uid = created.json()["data"]["id"]
    rev = client.post(
        f"/api/v1/users/{uid}/revoke-sessions",
        json={"reason": "Security rotation drill"},
        headers=_csrf_headers(adm_csrf),
    )
    assert rev.status_code == 200
    assert rev.json()["data"]["user_id"] == uid

    # Demo Admin hitting require_permission denied (or Demo Viewer hitting Admin route -> 403 audit)
    vw_cred = client.post(
        "/api/v1/auth/demo-access",
        json={"role": UserRole.DEMO_VIEWER.value},
        headers={"Origin": "http://testserver"},
    ).json()["data"]
    vw_client = TestClient(app, base_url="http://testserver")  # type: ignore[arg-type]
    vw_csrf = login_client(vw_client, vw_cred["username"], vw_cred["password"])
    # Demo Viewer hitting Admin-only user creation route -> 403 INSUFFICIENT_PERMISSION audit
    assert (
        vw_client.post(
            "/api/v1/users",
            json={"username": "denied.user", "password": STRONG_PASS, "role": "VIEWER"},
            headers=_csrf_headers(vw_csrf),
        ).status_code
        == 403
    )
    # Also hit custom route with explicit CSRF to cover enforce_csrf_for_writes=False branch
    assert (
        vw_client.post("/api/v1/test-no-csrf-perm", headers=_csrf_headers(vw_csrf)).status_code
        == 200
    )
