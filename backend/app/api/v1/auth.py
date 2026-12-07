from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import (
    AppContainer,
    AuthContext,
    enforce_write_rate_limit,
    get_client_rate_key,
    get_container,
    get_current_auth,
    get_db,
    get_request_id,
    require_csrf,
)
from app.core.security.csrf import CSRFValidationError
from app.core.security.permissions import UserRole
from app.db.base import utc_now
from app.schemas.auth import (
    AuthenticatedUserView,
    ChangePasswordRequest,
    CSRFTokenResponse,
    DemoAccessCredentialsResponse,
    DemoAccessRequest,
    DemoConfigResponse,
    DemoPortalInfo,
    LoginRequest,
    LogoutResponse,
)
from app.schemas.common import ApiSuccessResponse
from app.services.auth_service import (
    authenticate_user,
    change_user_password,
    logout_user_session,
    provision_demo_portal_account,
)
from app.services.exceptions import ForbiddenError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=ApiSuccessResponse[AuthenticatedUserView])
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[AuthenticatedUserView]:
    """Authenticate credentials via Argon2id and set short-lived HttpOnly JWT + CSRF cookies."""
    rate_key = get_client_rate_key(request, container, suffix=payload.username.strip().lower())
    container.rate_limiter.check_and_record(
        bucket="auth.login",
        key=rate_key,
        limit=container.settings.login_rate_limit,
        window_seconds=container.settings.rate_limit_window_seconds,
    )
    try:
        container.csrf_service.validate_origin(
            origin=request.headers.get("Origin"),
            referer=request.headers.get("Referer"),
        )
    except CSRFValidationError as exc:
        raise ForbiddenError(code="INVALID_ORIGIN", message=str(exc)) from exc

    ttl_mins = (
        min(240, container.settings.access_token_ttl_minutes * 8)
        if payload.remember_me
        else container.settings.access_token_ttl_minutes
    )
    user, ses, access_jwt = authenticate_user(
        db,
        username=payload.username,
        password=payload.password,
        password_service=container.password_service,
        jwt_service=container.jwt_service,
        request_id=get_request_id(request),
        ttl_minutes=ttl_mins,
    )
    csrf_tok = container.csrf_service.issue_token(ses.token_jti)
    max_age = max(60, int((ses.expires_at - ses.created_at).total_seconds()))
    response.set_cookie(
        key=container.settings.cookie_name,
        value=access_jwt,
        max_age=max_age,
        path=container.settings.cookie_path,
        secure=container.settings.cookie_secure,
        httponly=True,
        samesite=container.settings.cookie_same_site,
    )
    response.set_cookie(
        key=container.settings.csrf_cookie_name,
        value=csrf_tok,
        max_age=max_age,
        path=container.settings.cookie_path,
        secure=container.settings.cookie_secure,
        httponly=False,
        samesite=container.settings.cookie_same_site,
    )
    return ApiSuccessResponse(
        data=AuthenticatedUserView.model_validate(user),
        request_id=get_request_id(request),
    )


_DEMO_PORTAL_CATALOG: tuple[DemoPortalInfo, ...] = (
    DemoPortalInfo(
        role=UserRole.DEMO_ADMIN,
        title="Administrator / Auditor",
        job_title="Regional System Administrator — Demo",
        description=(
            "Manage users, inspect audit records, review access requests "
            "and explore governance controls."
        ),
        landing_route="/approvals-audit",
    ),
    DemoPortalInfo(
        role=UserRole.DEMO_SUPPLY_MANAGER,
        title="Supply Manager",
        job_title="Regional Healthcare Supply Coordinator",
        description=(
            "Monitor network stock, review shortages, redistribute resources "
            "and inspect procurement recommendations."
        ),
        landing_route="/",
    ),
    DemoPortalInfo(
        role=UserRole.DEMO_PHARMACIST,
        title="Pharmacist",
        job_title="Facility Pharmacist",
        description=(
            "Explore facility inventory, medicine batches, expiry monitoring "
            "and FEFO workflows."
        ),
        landing_route="/inventory",
    ),
    DemoPortalInfo(
        role=UserRole.DEMO_VIEWER,
        title="Viewer / Evaluator",
        job_title="Healthcare Network Observer",
        description=(
            "Explore dashboards, forecasts, network intelligence and reports in read-only mode."
        ),
        landing_route="/",
    ),
)


@router.get("/demo-config", response_model=ApiSuccessResponse[DemoConfigResponse])
def read_demo_config(
    request: Request,
    response: Response,
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[DemoConfigResponse]:
    """Report server-enforced public demo availability without leaking privileged accounts."""
    response.headers["Cache-Control"] = "no-store"
    return ApiSuccessResponse(
        data=DemoConfigResponse(
            demo_mode=container.settings.demo_mode,
            environment_badge="Synthetic Demo Sandbox",
            ttl_minutes=container.settings.demo_credential_ttl_minutes,
            role_label=UserRole.DEMO_VIEWER.value,
            portals=_DEMO_PORTAL_CATALOG if container.settings.demo_mode else (),
        ),
        request_id=get_request_id(request),
    )


@router.post("/demo-access", response_model=ApiSuccessResponse[DemoAccessCredentialsResponse])
def request_public_demo_access(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
    payload: Annotated[DemoAccessRequest | None, Body()] = None,
) -> ApiSuccessResponse[DemoAccessCredentialsResponse]:
    """Issue or regenerate rate-limited, short-lived, sandbox-isolated role demo credentials."""
    response.headers["Cache-Control"] = "no-store"
    if not container.settings.demo_mode:
        raise ForbiddenError(
            code="DEMO_MODE_DISABLED",
            message="Public demonstration access is disabled on this environment.",
        )
    try:
        container.csrf_service.validate_origin(
            origin=request.headers.get("Origin"),
            referer=request.headers.get("Referer"),
        )
    except CSRFValidationError as exc:
        raise ForbiddenError(code="INVALID_ORIGIN", message=str(exc)) from exc

    rate_key = get_client_rate_key(request, container, suffix="public-demo")
    container.rate_limiter.check_and_record(
        bucket="auth.demo_access",
        key=rate_key,
        limit=container.settings.demo_access_rate_limit,
        window_seconds=container.settings.rate_limit_window_seconds,
    )
    req_role = payload.role if payload is not None else UserRole.DEMO_REVIEWER
    regen_tok = payload.regeneration_token if payload is not None else None
    user, raw_password, landing_route, next_regen_tok = provision_demo_portal_account(
        db,
        role=req_role,
        password_service=container.password_service,
        ttl_minutes=container.settings.demo_credential_ttl_minutes,
        max_active_accounts=container.settings.demo_max_active_accounts,
        request_id=get_request_id(request),
        regen_secret=container.settings.csrf_secret_key,
        regeneration_token=regen_tok,
    )
    return ApiSuccessResponse(
        data=DemoAccessCredentialsResponse(
            display_name=user.display_name or "MedSupply Demo Reviewer",
            job_title=user.job_title or "Regional Supply Coordinator — Demo Reviewer",
            username=user.username,
            password=raw_password,
            role=UserRole(user.role),
            assigned_facility_id=user.assigned_facility_id,
            sandbox_id=user.sandbox_id,
            landing_route=landing_route,
            environment_badge="Synthetic Demo Sandbox",
            expires_at=user.expires_at or utc_now(),
            ttl_seconds=container.settings.demo_credential_ttl_minutes * 60,
            regeneration_token=next_regen_tok,
        ),
        request_id=get_request_id(request),
    )


@router.get("/csrf", response_model=ApiSuccessResponse[CSRFTokenResponse])
def get_csrf_token(
    request: Request,
    response: Response,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[CSRFTokenResponse]:
    """Issue a session-bound signed CSRF token cookie for authenticated writes."""
    csrf_tok = container.csrf_service.issue_token(auth.session_record.token_jti)
    response.set_cookie(
        key=container.settings.csrf_cookie_name,
        value=csrf_tok,
        max_age=container.settings.access_token_ttl_minutes * 60,
        path=container.settings.cookie_path,
        secure=container.settings.cookie_secure,
        httponly=False,
        samesite=container.settings.cookie_same_site,
    )
    return ApiSuccessResponse(
        data=CSRFTokenResponse(csrf_token=csrf_tok),
        request_id=get_request_id(request),
    )


@router.get("/me", response_model=ApiSuccessResponse[AuthenticatedUserView])
def read_me(
    request: Request,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
) -> ApiSuccessResponse[AuthenticatedUserView]:
    """Return currently authenticated user profile without secrets or password hash."""
    return ApiSuccessResponse(
        data=AuthenticatedUserView.model_validate(auth.user),
        request_id=get_request_id(request),
    )


@router.post("/logout", response_model=ApiSuccessResponse[LogoutResponse])
def logout(
    request: Request,
    response: Response,
    auth: Annotated[AuthContext, Depends(require_csrf)],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[LogoutResponse]:
    """Revoke current server session and clear auth/CSRF cookies."""
    enforce_write_rate_limit(bucket="auth.logout", auth=auth, container=container)
    revoked = logout_user_session(
        db,
        user=auth.user,
        user_session=auth.session_record,
        request_id=get_request_id(request),
    )
    response.delete_cookie(container.settings.cookie_name, path=container.settings.cookie_path)
    response.delete_cookie(container.settings.csrf_cookie_name, path=container.settings.cookie_path)
    return ApiSuccessResponse(
        data=LogoutResponse(
            logged_out=True,
            revoked_session_id=revoked.session_id,
            revoked_at=revoked.revoked_at or utc_now(),
        ),
        request_id=get_request_id(request),
    )


@router.post("/change-password", response_model=ApiSuccessResponse[AuthenticatedUserView])
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    auth: Annotated[AuthContext, Depends(require_csrf)],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[AuthenticatedUserView]:
    """Rotate password, invalidate prior sessions/tokens, and clear current cookies."""
    enforce_write_rate_limit(bucket="auth.change_password", auth=auth, container=container)
    change_user_password(
        db,
        user=auth.user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        password_service=container.password_service,
        request_id=get_request_id(request),
    )
    response.delete_cookie(container.settings.cookie_name, path=container.settings.cookie_path)
    response.delete_cookie(container.settings.csrf_cookie_name, path=container.settings.cookie_path)
    return ApiSuccessResponse(
        data=AuthenticatedUserView.model_validate(auth.user),
        request_id=get_request_id(request),
    )
