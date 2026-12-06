class AppServiceError(Exception):
    """Base application-layer error mapped safely to public HTTP responses without traces."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int,
        details: dict[str, str | int | float | bool | None] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details: dict[str, str | int | float | bool | None] = details or {}
        super().__init__(message)


class AuthenticationError(AppServiceError):
    """HTTP 401 authentication failure using generic messages to stop enumeration."""

    def __init__(self, message: str = "Invalid authentication credentials.") -> None:
        super().__init__(code="AUTHENTICATION_FAILED", message=message, status_code=401)


class ForbiddenError(AppServiceError):
    """HTTP 403 server-side authorization or facility scope failure."""

    def __init__(self, code: str = "FORBIDDEN", message: str = "Access denied.") -> None:
        super().__init__(code=code, message=message, status_code=403)


class ResourceNotFoundError(AppServiceError):
    """HTTP 404 safe missing or hidden record error."""

    def __init__(self, code: str = "NOT_FOUND", message: str = "Resource not found.") -> None:
        super().__init__(code=code, message=message, status_code=404)


class WorkflowConflictError(AppServiceError):
    """HTTP 409 optimistic version, double-allocation, or idempotency payload conflict."""

    def __init__(
        self,
        *,
        code: str = "WORKFLOW_CONFLICT",
        message: str = "Workflow state or inventory changed; refresh and retry.",
        details: dict[str, str | int | float | bool | None] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class WorkflowValidationError(AppServiceError):
    """HTTP 422 workflow transition or domain validation rejection."""

    def __init__(
        self,
        *,
        code: str = "WORKFLOW_VALIDATION_ERROR",
        message: str,
        details: dict[str, str | int | float | bool | None] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)
