# MedSupply Tamper-Evident Audit Architecture (Module 06)

## 1. Goals & Threat Model

The audit subsystem (`backend/app/models/audit_log.py`, `backend/app/services/audit_service.py`, `backend/app/api/v1/audit.py`) provides a cryptographically verifiable, strictly monotonic, append-only record of security and operational workflow events.

Security properties guaranteed against post-hoc database modification:
- Any field alteration (reason, status, actor, metadata, timestamp) invalidates `current_hash` -> detected as `AuditFailureType.HASH_MISMATCH`.
- Modifying historical `previous_hash` values or splicing entries out of order invalidates link continuity -> detected as `AuditFailureType.BROKEN_PREVIOUS_HASH` (or `AuditFailureType.INVALID_GENESIS_LINK` at sequence `1`).
- Deleting an intermediate entry breaks strict sequence continuity `1..N` -> detected as `AuditFailureType.SEQUENCE_GAP`.

---

## 2. Ledger Schema & Sensitive-Data Redaction

Each `AuditLogEntry` row (`audit_log_entries`) persists:
- `sequence_number` (unique `1..N` strictly increasing integer without gaps)
- `event_id` (`EVT-<16-hex>` unique identifier)
- `actor_user_id` (nullable FK to `users.id` for unauthenticated/bootstrap events), `actor_role`
- `action` (`AuditAction` enum, covering `USER_*`, `LOGIN_*`, `LOGOUT`, `PASSWORD_CHANGED`, `TRANSFER_*`, `PROCUREMENT_*`, `WORKFLOW_*`, `SIMULATOR_RESET`, `SECURITY_POLICY_REJECTION`)
- `entity_type`, `entity_id`, `previous_status`, `new_status`, `reason`
- `event_timestamp_iso` (timezone-aware UTC ISO-8601 string)
- `request_id` (`REQ-*` correlation header) and `idempotency_key`
- `before_state_json`, `after_state_json`
- `previous_hash`, `current_hash`

Before hashing and persistence, `_sanitize_state` redacts any key containing sensitive markers (`password`, `secret`, `token`, `cookie`, `hash`, `csrf`) with `"[REDACTED]"` and normalizes floating-point values deterministically via `round(val, 6)`.

---

## 3. Canonical JSON & Hash Chain Construction

1. **Genesis Link (`GENESIS_HASH`)**: Entry `sequence_number == 1` links to `64 * "0"`.
2. **Serialized Sequencing**: `append_audit_event` runs inside the caller's active `BEGIN IMMEDIATE` transaction, querying `ORDER BY sequence_number DESC LIMIT 1` to retrieve `(last_seq, last_hash)`.
3. **Canonical Payload (`build_audit_canonical_payload` + `canonicalize_json`)**:
   - Uses `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False)` for byte-identical canonical representation across runs.
   - Binds all semantic event columns plus `previous_hash`, `before_state_json`, and `after_state_json` into the canonical payload.
4. **SHA-256 Digest (`compute_audit_hash`)**: Stores the 64-character lowercase hex SHA-256 digest in `current_hash`.
5. **Atomicity**: Workflow transitions, reservations, decisions, and `append_audit_event` share a single database transaction — if any operation rolls back, neither the workflow change nor a dangling audit entry persists.

---

## 4. Read-Only Chain Verification (`verify_audit_chain`)

Exposed to `ADMIN` users via `GET /api/v1/audit-log/verify`:
- Uses `.execution_options(populate_existing=True)` on `SELECT ... ORDER BY sequence_number ASC` so verification always inspects live persisted database state rather than stale ORM session caches.
- Walks sequences `1..N` read-only without mutating any table:
  1. Checks `entry.sequence_number == expected_seq` (`SEQUENCE_GAP`).
  2. Checks `entry.previous_hash == expected_prev_hash` (`INVALID_GENESIS_LINK` at `1`, `BROKEN_PREVIOUS_HASH` for `> 1`).
  3. Reconstructs the canonical JSON payload from persisted fields and verifies `compute_audit_hash(...) == entry.current_hash` (`HASH_MISMATCH`).
- Returns `AuditVerificationResult` with `verified`, `total_entries_checked`, `first_invalid_sequence`, `verification_failure_type`, `chain_head_hash`, `last_verified_sequence`, and `verification_timestamp`.
- On an empty chain (`0` entries), returns `verified=True`, `total_entries_checked=0`.
- Verified performance on `10,000` hash-chained entries (`scripts/benchmark_security_workflow.py`): full chain verification completes in sub-second wall-clock time on local SQLite.
