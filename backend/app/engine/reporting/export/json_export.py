import json

from pydantic import ValidationError

from app.engine.reporting.constants import EXPORT_JSON_SCHEMA_VERSION
from app.engine.reporting.domain import RegionalOperationalReport
from app.engine.reporting.validation import (
    ReportingValidationError,
    is_object_mapping,
    verify_no_sensitive_keys,
)


def export_report_json(report: RegionalOperationalReport) -> str:
    """Serialize RegionalOperationalReport into deterministic, secret-free canonical JSON."""
    payload = report.model_dump(mode="json")
    verify_no_sensitive_keys(payload, path="export_json")
    return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=True)


def validate_and_import_report_json(raw_json: str) -> RegionalOperationalReport:
    """Strictly parse and validate an exported JSON report checking schema version & security."""
    if not isinstance(raw_json, str) or not raw_json.strip():
        raise ReportingValidationError("Exported report JSON payload cannot be empty.")
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise ReportingValidationError(f"Malformed exported report JSON: {exc}") from exc

    if not is_object_mapping(parsed):
        raise ReportingValidationError("Exported report JSON root must be a JSON object.")

    schema_ver = parsed.get("schema_version")
    if not isinstance(schema_ver, str) or schema_ver != EXPORT_JSON_SCHEMA_VERSION:
        raise ReportingValidationError(
            f"Unsupported or missing report JSON schema_version: {schema_ver!r}; "
            f"expected {EXPORT_JSON_SCHEMA_VERSION!r}."
        )

    verify_no_sensitive_keys(parsed, path="import_json")
    try:
        return RegionalOperationalReport.model_validate(parsed)
    except ValidationError as exc:
        raise ReportingValidationError(f"Invalid exported report payload: {exc}") from exc
