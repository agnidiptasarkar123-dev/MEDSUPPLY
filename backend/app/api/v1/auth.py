from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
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
from app.db.base import utc_now
from app.schemas.auth import (
    AuthenticatedUserView,
    ChangePasswordRequest,
    CSRFTokenResponse,
    LoginRequest,
    LogoutResponse,
)
from app.schemas.common import ApiSuccessResponse
from app.services.auth_service import (
    authenticate_user,
    change_user_password,
    logout_user_session,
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

    user, ses, access_jwt = authenticate_user(
        db,
        username=payload.username,
        password=payload.password,
        password_service=container.password_service,
        jwt_service=container.jwt_service,
        request_id=get_request_id(request),
        ttl_minutes=container.settings.access_token_ttl_minutes,
    )
    csrf_tok = container.csrf_service.issue_token(ses.token_jti)
    max_age = container.settings.access_token_ttl_minutes * 60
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
