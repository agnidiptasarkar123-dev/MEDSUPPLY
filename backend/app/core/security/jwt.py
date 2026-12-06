import datetime
import secrets
from collections.abc import Callable

import jwt
from jwt import InvalidTokenError
from pydantic import BaseModel, ConfigDict

from app.core.config import SecuritySettings

ALLOWED_HMAC_ALGORITHMS: frozenset[str] = frozenset({"HS256", "HS384", "HS512"})


class JWTValidationError(ValueError):
    """Raised when an access token fails signature, algorithm, claim, or lifetime checks."""


class AccessTokenClaims(BaseModel):
    """Strict decoded claims contract for short-lived MedSupply access tokens."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sub: str
    jti: str
    iat: int
    exp: int
    iss: str
    aud: str
    token_type: str
    token_version: int


class JWTService:
    """HS256/384/512 JWT issuer and validator rejecting algorithm confusion and clock drift."""

    def __init__(
        self,
        settings: SecuritySettings,
        *,
        now_fn: Callable[[], datetime.datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._now_fn = now_fn or (lambda: datetime.datetime.now(datetime.UTC))

    def issue_access_token(
        self,
        *,
        user_id: str,
        token_version: int,
        jti: str | None = None,
    ) -> tuple[str, AccessTokenClaims]:
        """Issue a short-lived signed access JWT containing explicit session and version claims."""
        now = self._now_fn()
        iat = int(now.timestamp())
        exp = iat + (self._settings.access_token_ttl_minutes * 60)
        token_jti = jti if jti is not None else secrets.token_urlsafe(24)

        claims = AccessTokenClaims(
            sub=user_id,
            jti=token_jti,
            iat=iat,
            exp=exp,
            iss=self._settings.jwt_issuer,
            aud=self._settings.jwt_audience,
            token_type="access",
            token_version=token_version,
        )
        encoded = jwt.encode(
            claims.model_dump(),
            self._settings.jwt_secret_key,
            algorithm=self._settings.jwt_algorithm,
        )
        return encoded, claims

    def decode_and_validate(self, token: str) -> AccessTokenClaims:
        """Validate header algorithm, cryptographic signature, issuer, audience, iat, and exp."""
        if not token or not isinstance(token, str):
            raise JWTValidationError("Authentication token is missing.")

        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise JWTValidationError("Malformed authentication token header.") from exc

        alg = header.get("alg")
        if not isinstance(alg, str) or alg not in ALLOWED_HMAC_ALGORITHMS:
            raise JWTValidationError("Rejected unsupported JWT signing algorithm.")
        if alg != self._settings.jwt_algorithm:
            raise JWTValidationError("Token algorithm does not match server policy.")

        now = self._now_fn()
        try:
            raw_payload = jwt.decode(
                token,
                self._settings.jwt_secret_key,
                algorithms=[self._settings.jwt_algorithm],
                issuer=self._settings.jwt_issuer,
                audience=self._settings.jwt_audience,
                leeway=self._settings.clock_skew_seconds,
                options={
                    "require": [
                        "sub",
                        "jti",
                        "iat",
                        "exp",
                        "iss",
                        "aud",
                        "token_type",
                        "token_version",
                    ],
                    "verify_signature": True,
                    "verify_exp": False,
                    "verify_iat": False,
                },
            )
        except InvalidTokenError as exc:
            raise JWTValidationError("Invalid or expired authentication token.") from exc

        try:
            claims = AccessTokenClaims.model_validate(raw_payload)
        except Exception as exc:
            raise JWTValidationError("Malformed authentication token claims.") from exc

        if claims.token_type != "access":
            raise JWTValidationError("Invalid token_type claim.")
        if not claims.sub or not claims.jti or isinstance(raw_payload.get("token_version"), bool):
            raise JWTValidationError("Invalid subject, jti, or token_version claim.")

        max_allowed_iat = int(now.timestamp()) + self._settings.clock_skew_seconds
        if claims.iat > max_allowed_iat:
            raise JWTValidationError("Token issued-at timestamp exceeds future clock tolerance.")
        if claims.exp <= int(now.timestamp()) - self._settings.clock_skew_seconds:
            raise JWTValidationError("Authentication token has expired.")

        return claims
