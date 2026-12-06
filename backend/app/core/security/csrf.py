import hashlib
import hmac
import secrets

from app.core.config import SecuritySettings


class CSRFValidationError(ValueError):
    """Raised when a double-submit CSRF token or Origin check fails."""


class CSRFService:
    """Signed double-submit CSRF generator and constant-time session-bound validator."""

    def __init__(self, settings: SecuritySettings) -> None:
        self._settings = settings
        self._key = settings.csrf_secret_key.encode("utf-8")

    def issue_token(self, session_binding: str) -> str:
        """Issue ``nonce.hmac_signature`` cryptographically bound to session or pre-login tag."""
        nonce = secrets.token_urlsafe(24)
        payload = f"{nonce}:{session_binding}".encode()
        sig = hmac.new(self._key, payload, hashlib.sha256).hexdigest()
        return f"{nonce}.{sig}"

    def validate_double_submit(
        self,
        *,
        cookie_token: str | None,
        header_token: str | None,
        session_binding: str,
    ) -> None:
        """Require matching cookie + header CSRF tokens signed for ``session_binding``."""
        if not cookie_token or not header_token:
            raise CSRFValidationError("Missing CSRF cookie or X-CSRF-Token header.")
        if not hmac.compare_digest(cookie_token, header_token):
            raise CSRFValidationError("CSRF token mismatch between cookie and header.")
        parts = header_token.split(".", 1)
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise CSRFValidationError("Malformed CSRF token structure.")
        nonce, provided_sig = parts
        expected_sig = hmac.new(
            self._key,
            f"{nonce}:{session_binding}".encode(),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(provided_sig, expected_sig):
            raise CSRFValidationError("Invalid CSRF cryptographic signature.")

    def validate_origin(
        self,
        *,
        origin: str | None,
        referer: str | None = None,
    ) -> None:
        """Validate Origin (or fallback Referer prefix) against configured trusted origins."""
        candidate = origin
        if not candidate and referer:
            scheme_split = referer.split("://", 1)
            if len(scheme_split) == 2:
                host_part = scheme_split[1].split("/", 1)[0]
                candidate = f"{scheme_split[0]}://{host_part}"
        if not candidate or candidate not in self._settings.trusted_origins:
            raise CSRFValidationError("Untrusted or missing request Origin.")
