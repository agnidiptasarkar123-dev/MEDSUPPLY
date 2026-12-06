import json

import pytest
from app.engine.reporting import (
    ReportingSecurityError,
    ReportingValidationError,
    export_report_json,
    generate_operational_report,
    validate_and_import_report_json,
)

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_json_export_is_deterministic_roundtrip_and_rejects_bad_schema_or_secrets() -> None:
    snap = make_full_reporting_snapshot()
    rep = generate_operational_report(snap)
    raw1 = export_report_json(rep)
    raw2 = export_report_json(rep)
    assert raw1 == raw2
    assert '"schema_version": "1.0.0"' in raw1

    imported = validate_and_import_report_json(raw1)
    assert imported.report_id == rep.report_id

    with pytest.raises(ReportingValidationError):
        validate_and_import_report_json("")
    with pytest.raises(ReportingValidationError):
        validate_and_import_report_json("{not valid json")
    with pytest.raises(ReportingValidationError):
        validate_and_import_report_json("[1, 2, 3]")

    bad_ver = json.loads(raw1)
    bad_ver["schema_version"] = "9.9.9"
    with pytest.raises(ReportingValidationError):
        validate_and_import_report_json(json.dumps(bad_ver))

    secret_inj = json.loads(raw1)
    secret_inj["password_hash"] = "$argon2id$leak"
    with pytest.raises(ReportingSecurityError):
        validate_and_import_report_json(json.dumps(secret_inj))

    bad_fields = json.loads(raw1)
    bad_fields["unexpected_extra_key"] = 123
    with pytest.raises(ReportingValidationError):
        validate_and_import_report_json(json.dumps(bad_fields))
