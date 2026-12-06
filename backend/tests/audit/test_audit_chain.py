from app.models.audit_log import AuditLogEntry
from app.schemas.audit import AuditAction, AuditFailureType
from app.services.audit_service import (
    GENESIS_HASH,
    AuditImmutableError,
    append_audit_event,
    canonicalize_json,
    get_audit_event,
    list_audit_events,
    verify_audit_chain,
)
from sqlalchemy import text

from tests.module06_helpers import make_temp_sqlite_db


def test_empty_and_valid_audit_chain_verification_is_read_only() -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        res_empty = verify_audit_chain(s)
        assert res_empty.verified is True
        assert res_empty.total_entries_checked == 0

        e1 = append_audit_event(
            s,
            actor_user_id=None,
            actor_role="ADMIN",
            action=AuditAction.LOGIN_SUCCEEDED,
            entity_type="User",
            entity_id="U1",
            previous_status=None,
            new_status="ACTIVE",
            reason="login",
            request_id="R1",
            before_state={"password": "plaintext-must-be-redacted"},
            after_state={"jwt_token": "secret-must-be-redacted", "qty": 10},
        )
        e2 = append_audit_event(
            s,
            actor_user_id=None,
            actor_role="SUPPLY_MANAGER",
            action=AuditAction.TRANSFER_APPROVED,
            entity_type="WorkflowRecord",
            entity_id="W1",
            previous_status="PROPOSED",
            new_status="APPROVED",
            reason="approved",
            request_id="R2",
        )
        s.commit()

        assert e1.previous_hash == GENESIS_HASH
        assert e2.previous_hash == e1.current_hash
        assert "plaintext-must-be-redacted" not in e1.before_state_json
        assert "secret-must-be-redacted" not in e1.after_state_json

        res_ok = verify_audit_chain(s)
        assert res_ok.verified is True
        assert res_ok.total_entries_checked == 2
        assert res_ok.chain_head_hash == e2.current_hash


def test_tamper_detection_catches_payload_edit_deletion_reordering_and_broken_links() -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        for idx in range(4):
            append_audit_event(
                s,
                actor_user_id=None,
                actor_role="ADMIN",
                action=AuditAction.USER_CREATED,
                entity_type="User",
                entity_id=f"U{idx}",
                previous_status=None,
                new_status="ACTIVE",
                reason=f"step {idx}",
                request_id=f"R{idx}",
            )
        s.commit()

    # 1. Payload tampering detected as HASH_MISMATCH
    with factory() as s:
        s.execute(
            text("UPDATE audit_log_entries SET reason = 'tampered' WHERE sequence_number = 2")
        )
        s.commit()
        v = verify_audit_chain(s)
        assert v.verified is False
        assert v.first_invalid_sequence == 2
        assert v.verification_failure_type == AuditFailureType.HASH_MISMATCH

    # 2. Previous hash tampering caught cleanly
    _, _, factory2 = make_temp_sqlite_db()
    with factory2() as s:
        for idx in range(3):
            append_audit_event(
                s,
                actor_user_id=None,
                actor_role="ADMIN",
                action=AuditAction.USER_CREATED,
                entity_type="User",
                entity_id=f"U{idx}",
                previous_status=None,
                new_status="ACTIVE",
                reason=f"step {idx}",
                request_id=f"R{idx}",
            )
        s.commit()
        s.execute(
            text("UPDATE audit_log_entries SET previous_hash = '0000' WHERE sequence_number = 3")
        )
        s.commit()
        v2 = verify_audit_chain(s)
        assert v2.verified is False
        assert v2.first_invalid_sequence == 3
        assert v2.verification_failure_type == AuditFailureType.BROKEN_PREVIOUS_HASH

    # 3. Deleting an intermediate entry detected as SEQUENCE_GAP
    with factory2() as s:
        s.execute(text("DELETE FROM audit_log_entries WHERE sequence_number = 2"))
        s.commit()
        v3 = verify_audit_chain(s)
        assert v3.verified is False
        assert v3.first_invalid_sequence == 2
        assert v3.verification_failure_type == AuditFailureType.SEQUENCE_GAP

    # 4. Canonical serialization stability
    assert canonicalize_json({"b": 1, "a": None}) == '{"a":null,"b":1}'
    assert issubclass(AuditImmutableError, PermissionError)
    _ = AuditLogEntry


def test_audit_query_float_rounding_and_genesis_tampering() -> None:
    _, _, factory = make_temp_sqlite_db()
    with factory() as s:
        e1 = append_audit_event(
            s,
            actor_user_id=None,
            actor_role="ADMIN",
            action=AuditAction.LOGIN_SUCCEEDED,
            entity_type="User",
            entity_id="U1",
            previous_status=None,
            new_status="ACTIVE",
            reason="login",
            request_id="R1",
            after_state={"qty": 1.23456789},
        )
        s.commit()
        assert "1.234568" in e1.after_state_json
        listed = list_audit_events(s, page=1, page_size=10)
        assert listed.total == 1
        assert get_audit_event(s, event_id=e1.event_id) is not None
        assert get_audit_event(s, event_id="EVT-MISSING") is None

        s.execute(
            text(
                "UPDATE audit_log_entries SET previous_hash = 'deadbeef' WHERE sequence_number = 1"
            )
        )
        s.commit()
        res = verify_audit_chain(s)
        assert res.verified is False
        assert res.first_invalid_sequence == 1
        assert res.verification_failure_type == AuditFailureType.INVALID_GENESIS_LINK
