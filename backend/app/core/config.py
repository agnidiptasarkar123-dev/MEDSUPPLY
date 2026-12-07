import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

MIN_SIGNING_SECRET_CHARS: int = 32
WEAK_SECRET_MARKERS: frozenset[str] = frozenset(
    {"changeme", "secret", "password", "default", "dev-secret", "test-secret", "admin123"}
)


class SecurityConfigError(ValueError):
    """Raised when security configuration violates minimum secret or cookie policies."""


class SecuritySettings(BaseModel):
    """Environment-driven application security configuration without hardcoded secrets."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    environment: Literal["production", "development", "test"] = "production"
    database_url: str = "sqlite:///./medsupply.db"
    jwt_secret_key: str
    csrf_secret_key: str
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    jwt_issuer: str = "medsupply-api"
    jwt_audience: str = "medsupply-clients"
    access_token_ttl_minutes: int = 15
    clock_skew_seconds: int = 5
    cookie_name: str = "medsupply_access_token"
    csrf_cookie_name: str = "medsupply_csrf_token"
    cookie_path: str = "/api/v1"
    cookie_same_site: Literal["lax", "strict"] = "lax"
    cookie_secure: bool = True
    hsts_enabled: bool = True
    trusted_origins: tuple[str, ...] = ("https://localhost",)
    trust_proxy_headers: bool = False
    min_password_length: int = 12
    max_password_length: int = 1024
    argon2_time_cost: int = 3
    argon2_memory_cost_kib: int = 65536
    argon2_parallelism: int = 2
    rate_limit_window_seconds: int = 60
    login_rate_limit: int = 10
    write_rate_limit: int = 30
    audit_verify_rate_limit: int = 10
    demo_mode: bool = True
    demo_credential_ttl_minutes: int = 30
    demo_max_active_accounts: int = 50
    demo_access_rate_limit: int = 10
    display_timezone: str = "Asia/Kolkata"

    @field_validator("jwt_secret_key", "csrf_secret_key", mode="before")
    @classmethod
    def _validate_secret(cls, value: object, info: object) -> str:
        field_name = str(getattr(info, "field_name", "secret"))
        if not isinstance(value, str) or len(value.strip()) < MIN_SIGNING_SECRET_CHARS:
            raise SecurityConfigError(
                f"{field_name} must be at least {MIN_SIGNING_SECRET_CHARS} characters."
            )
        if any(marker in value.strip().lower() for marker in WEAK_SECRET_MARKERS):
            raise SecurityConfigError(f"{field_name} cannot use a weak placeholder value.")
        return value

    @field_validator("trusted_origins", mode="after")
    @classmethod
    def _reject_wildcard_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        for origin in origins:
            if "*" in origin:
                raise SecurityConfigError(
                    "Wildcard origins ('*') are forbidden when credentialed cookies are enabled."
                )
        return origins

    @field_validator("cookie_secure", mode="after")
    @classmethod
    def _check_secure_cookie(cls, secure: bool, info: object) -> bool:
        data = getattr(info, "data", {})
        env = data.get("environment", "production")
        if env == "production" and not secure:
            raise SecurityConfigError("cookie_secure cannot be disabled in production.")
        return secure

    @field_validator("hsts_enabled", mode="after")
    @classmethod
    def _check_hsts(cls, hsts: bool, info: object) -> bool:
        data = getattr(info, "data", {})
        env = data.get("environment", "production")
        if env == "production" and not hsts:
            raise SecurityConfigError("HSTS must remain enabled in production.")
        return hsts

    @classmethod
    def from_env(cls) -> "SecuritySettings":
        """Load explicit security settings from OS environment without fallback secrets."""
        env_raw = os.environ.get("MEDSUPPLY_ENV", "production")
        env: Literal["production", "development", "test"]
        if env_raw == "production":
            env = "production"
        elif env_raw == "development":
            env = "development"
        elif env_raw == "test":
            env = "test"
        else:
            raise SecurityConfigError(f"Unsupported MEDSUPPLY_ENV: {env_raw!r}.")
        origins_raw = os.environ.get("MEDSUPPLY_TRUSTED_ORIGINS", "https://localhost")
        origins = tuple(o.strip() for o in origins_raw.split(",") if o.strip())
        is_prod = env == "production"
        demo_mode_raw = os.environ.get("MEDSUPPLY_DEMO_MODE")
        if demo_mode_raw is None:
            demo_mode = not is_prod
        else:
            demo_mode = demo_mode_raw.strip().lower() in ("1", "true", "yes", "on")
        display_tz = (
            os.environ.get("MEDSUPPLY_DISPLAY_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"
        )
        return cls(
            environment=env,
            database_url=os.environ.get("MEDSUPPLY_DATABASE_URL", "sqlite:///./medsupply.db"),
            jwt_secret_key=os.environ.get("MEDSUPPLY_JWT_SECRET_KEY", ""),
            csrf_secret_key=os.environ.get("MEDSUPPLY_CSRF_SECRET_KEY", ""),
            cookie_secure=is_prod,
            hsts_enabled=is_prod,
            trusted_origins=origins,
            demo_mode=demo_mode,
            display_timezone=display_tz,
        )
