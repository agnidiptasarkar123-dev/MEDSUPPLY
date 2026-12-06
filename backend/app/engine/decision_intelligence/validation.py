from app.engine.forecasting.validation import ForecastValidationError


class ExplanationValidationError(ForecastValidationError):
    """Raised when explanation inputs violate schema, provenance, or consistency rules."""


class ExplanationInvariantError(RuntimeError):
    """Raised when internal fact-registry or traceability invariants fail."""


class LLMProviderError(RuntimeError):
    """Base error for isolated optional LLM provider failures."""


class LLMProviderUnavailableError(LLMProviderError):
    """Raised when the optional LLM provider is disabled or unreachable."""


class LLMTimeoutError(LLMProviderError):
    """Raised when the optional LLM provider exceeds its time budget."""


class LLMRateLimitError(LLMProviderError):
    """Raised when the optional LLM provider rejects a request due to quota or rate limit."""
