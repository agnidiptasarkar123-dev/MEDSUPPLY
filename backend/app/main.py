import secrets
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import Engine

from app.api.deps import AppContainer
from app.api.v1.router import v1_router
from app.core.config import SecuritySettings
from app.core.security.csrf import CSRFService
from app.core.security.jwt import JWTService
from app.core.security.passwords import PasswordService
from app.core.security.rate_limiting import (
    RateLimitExceededError,
    SlidingWindowRateLimiter,
)
from app.db.session import initialize_database
from app.schemas.common import ApiErrorDetail, ApiErrorResponse
from app.services.exceptions import AppServiceError


def create_app(
    *,
    settings: SecuritySettings | None = None,
    engine: Engine | None = None,
) -> FastAPI:
    """Create configured FastAPI application with security headers, CORS, and handlers."""
    cfg = settings if settings is not None else SecuritySettings.from_env()
    if engine is None:
        _, session_factory = initialize_database(cfg.database_url)
    else:
        from app.db.migrations.runner import run_migrations
        from app.db.session import create_session_factory

        run_migrations(engine)
        session_factory = create_session_factory(engine)

    app = FastAPI(
        title="MedSupply Decision Intelligence & Approval API",
        version="1.0.0",
        docs_url=None if cfg.environment == "production" else "/docs",
        redoc_url=None,
    )
    app.state.container = AppContainer(
        settings=cfg,
        session_factory=session_factory,
        password_service=PasswordService(
            min_length=cfg.min_password_length,
            max_length=cfg.max_password_length,
            time_cost=cfg.argon2_time_cost,
            memory_cost_kib=cfg.argon2_memory_cost_kib,
            parallelism=cfg.argon2_parallelism,
        ),
        jwt_service=JWTService(cfg),
        csrf_service=CSRFService(cfg),
        rate_limiter=SlidingWindowRateLimiter(),
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.trusted_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key"],
    )

    @app.middleware("http")
    async def _security_and_request_id_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = f"REQ-{secrets.token_hex(8).upper()}"
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if cfg.hsts_enabled:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith("/api/v1/auth"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AppServiceError)
    async def _handle_app_error(request: Request, exc: AppServiceError) -> JSONResponse:
        req_id = str(getattr(request.state, "request_id", "REQ-ERROR"))
        body = ApiErrorResponse(
            error=ApiErrorDetail(code=exc.code, message=exc.message, details=exc.details),
            request_id=req_id,
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RateLimitExceededError)
    async def _handle_rate_limit(request: Request, exc: RateLimitExceededError) -> JSONResponse:
        req_id = str(getattr(request.state, "request_id", "REQ-RATELIMIT"))
        body = ApiErrorResponse(
            error=ApiErrorDetail(
                code="RATE_LIMIT_EXCEEDED",
                message=str(exc),
                details={"retry_after_seconds": exc.retry_after_seconds},
            ),
            request_id=req_id,
        )
        return JSONResponse(
            status_code=429,
            content=body.model_dump(),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        req_id = str(getattr(request.state, "request_id", "REQ-VAL"))
        body = ApiErrorResponse(
            error=ApiErrorDetail(
                code="VALIDATION_ERROR",
                message="Request payload or query parameters failed validation.",
                details={"error_count": len(exc.errors())},
            ),
            request_id=req_id,
        )
        return JSONResponse(status_code=422, content=body.model_dump())

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, _: Exception) -> JSONResponse:
        req_id = str(getattr(request.state, "request_id", "REQ-500"))
        body = ApiErrorResponse(
            error=ApiErrorDetail(
                code="INTERNAL_SERVER_ERROR",
                message=(
                    "An internal error prevented processing this request. "
                    "Retry or contact your administrator with the correlation ID."
                ),
            ),
            request_id=req_id,
        )
        return JSONResponse(status_code=500, content=body.model_dump())

    app.include_router(v1_router)
    return app
