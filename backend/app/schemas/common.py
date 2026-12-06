from pydantic import BaseModel, ConfigDict, model_validator


class PaginationMeta(BaseModel):
    """Consistent pagination metadata embedded inside ``meta.pagination``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    total: int
    page: int
    page_size: int
    total_pages: int


class ResponseMeta(BaseModel):
    """Uniform response metadata carrying request correlation ID and optional pagination."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    request_id: str
    pagination: PaginationMeta | None = None


class ApiErrorDetail(BaseModel):
    """Structured error body adhering to Section 27 API contract."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    message: str
    details: dict[str, str | int | float | bool | None] = {}


class ApiErrorResponse(BaseModel):
    """Consistent error envelope omitting stack traces and secrets."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    success: bool = False
    error: ApiErrorDetail
    request_id: str
    meta: ResponseMeta | None = None

    @model_validator(mode="after")
    def _ensure_meta(self) -> "ApiErrorResponse":
        if self.meta is None:
            object.__setattr__(self, "meta", ResponseMeta(request_id=self.request_id))
        return self


class ApiSuccessResponse[T](BaseModel):
    """Consistent generic success envelope containing typed data, request_id, and meta."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    success: bool = True
    data: T
    request_id: str
    meta: ResponseMeta | None = None

    @model_validator(mode="after")
    def _ensure_meta(self) -> "ApiSuccessResponse[T]":
        if self.meta is None:
            object.__setattr__(self, "meta", ResponseMeta(request_id=self.request_id))
        return self
