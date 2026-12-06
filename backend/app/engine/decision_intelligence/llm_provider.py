import datetime
import re
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from app.engine.decision_intelligence.domain import (
    ExplanationDepth,
    ExplanationType,
)
from app.engine.decision_intelligence.validation import LLMProviderUnavailableError

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


def sanitize_untrusted_text(text: str) -> str:
    """Strip control characters and collapse whitespace before building LLM payloads."""
    cleaned = _CONTROL_CHAR_RE.sub(" ", text)
    return " ".join(cleaned.split())


class LLMSanitizedFact(BaseModel):
    """Allowlisted, sanitized fact entry permitted in an optional LLM rephrasing payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: str
    label: str
    value_text: str
    unit: str
    epistemic_category: str
    entity_scope: str


class LLMSanitizedPayload(BaseModel):
    """Strictly allowlisted prompt payload; excludes secrets, DB handles, and raw logs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    explanation_id: str
    explanation_type: ExplanationType
    recommendation_id: str
    facility_id: str
    medicine_id: str
    snapshot_date: datetime.date
    target_depth: ExplanationDepth
    facts: tuple[LLMSanitizedFact, ...]
    canonical_summary: str
    canonical_plain_language: str


@runtime_checkable
class LLMProviderProtocol(Protocol):
    """Isolated adapter boundary for optional LLM prose rephrasing (never decision making)."""

    def rephrase(self, payload: LLMSanitizedPayload) -> str:
        """Return JSON matching ``LLMStructuredResponse`` or raise ``LLMProviderError``."""
        ...


class DisabledLLMProvider:
    """Default no-network provider stub enforcing deterministic execution when LLM is off."""

    def rephrase(self, payload: LLMSanitizedPayload) -> str:
        """Raise ``LLMProviderUnavailableError`` because optional LLM execution is disabled."""
        _ = payload
        raise LLMProviderUnavailableError("Optional LLM rephrasing provider is disabled.")
