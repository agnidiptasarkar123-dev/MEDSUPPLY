# MedSupply Human Approval & Workflow Architecture (Module 06)

## 1. Purpose & Domain Boundary

Module 06 turns deterministic intelligence outputs from Modules 01–04 into human-in-the-loop operational workflows backed by SQLite + SQLAlchemy (`backend/app/models/workflow.py`, `backend/app/services/approval_service.py`, `backend/app/services/revalidation_service.py`). Every decision acts strictly on simulated operational records (`SimulatedOperationalState`, `WorkflowRecord`, `InventoryReservation`) and produces an immutable `ApprovalDecision` plus a hash-chained `AuditLogEntry`.

---

## 2. Persisted Workflow State Machines

### Transfer Redistribution Lifecycle (`WorkflowKind.TRANSFER`, `TransferWorkflowStatus`)
- **`PROPOSED` -> `APPROVED`**: Requires `SUPPLY_MANAGER` permission (`REDISTRIBUTION_APPROVE`), non-self-approval (`wf.created_by_user_id != actor.id`), optimistic version match, live Modules 02–03 revalidation, and exclusive batch stock reservation (`InventoryReservation`).
- **`PROPOSED` -> `REQUIRES_REVIEW`**: Entered automatically whenever approval-time revalidation detects stale stock, expired donor batches, insufficient shelf life, safety-reserve violation, route overload, or resolved recipient shortage.
- **`PROPOSED` -> `REJECTED`**: Requires `SUPPLY_MANAGER` (`REDISTRIBUTION_REJECT`), valid `RejectionCategory`, and non-blank reason.
- **`APPROVED` -> `IN_TRANSIT`**: Simulated dispatch via `POST /api/v1/redistribution/workflows/{workflow_id}/dispatch` (`REDISTRIBUTION_DISPATCH`).
- **`IN_TRANSIT` -> `COMPLETED`**: Simulated receipt via `POST /api/v1/redistribution/workflows/{workflow_id}/complete` (`REDISTRIBUTION_COMPLETE`); scoped `PHARMACIST` restricted to the receiving `to_facility_id`; updates `InventoryReservation.status` from `ACTIVE` to `CONSUMED`.
- Terminal statuses (`REJECTED`, `COMPLETED`, `REQUIRES_REVIEW`) cannot transition back to `APPROVED` or downstream operational states (`WORKFLOW_INVALID_TRANSITION` -> `409 Conflict`).

### Procurement Lifecycle (`WorkflowKind.PROCUREMENT`, `ProcurementWorkflowStatus`)
- **`PENDING` -> `APPROVED`**: Requires `SUPPLY_MANAGER` (`PROCUREMENT_APPROVE`), exact match against `source_recommendation_id` and Scenario B `committed_order_quantity`, optimistic version check, and live Module 04 revalidation (`run_procurement_planning`).
- **`PENDING` -> `REQUIRES_REVIEW`**: Triggered automatically when current `SimulatedOperationalState` changes render committed order quantities stale (e.g., stock replenished or demand parameters altered).
- **`PENDING` -> `REJECTED`**: Requires `RejectionCategory` + non-blank reason (`POST /api/v1/procurement/workflows/{workflow_id}/reject`).
- **`APPROVED` -> `SIMULATED_ORDERED` -> `SIMULATED_RECEIVED`**: Sequential simulated execution steps (`/mark-ordered`, `/mark-received`).

---

## 3. Live Approval-Time Revalidation (`revalidation_service.py`)

Approvals never trust cached dashboard payloads alone. Within an active `BEGIN IMMEDIATE` database transaction:
1. **`revalidate_transfer_at_approval`**:
   - Verifies `source_recommendation_id` and `reviewed_quantity` match the persisted workflow.
   - Fetches live `SimulatedOperationalState` donor batches for `(facility_id, medicine_id)` and checks batch existence (`DONOR_BATCH_MISSING`), non-expiry (`DONOR_BATCH_EXPIRED`), minimum shelf life on arrival after `transit_days` (`INSUFFICIENT_SHELF_LIFE`), and route capacity (`ROUTE_CAPACITY_EXCEEDED`).
   - Computes batch unreserved stock net of active `InventoryReservation` records (`INSUFFICIENT_AVAILABLE_BATCH_STOCK`) and calls Module 02 FEFO `calculate_usable_stock` + Module 03 `calculate_required_donor_reserve` + `calculate_transferable_surplus` (`DONOR_SAFETY_RESERVE_VIOLATED`).
   - Re-evaluates recipient stock against `daily_demand * target_cover_days` (`RECIPIENT_NO_LONGER_IN_NEED`).
2. **`revalidate_procurement_at_approval`**:
   - Verifies `source_recommendation_id` and `reviewed_quantity`.
   - Loads live `SimulatedOperationalState` and active approved/in-transit transfer commitments for `(facility_id, medicine_id)` and calls Module 04 `run_procurement_planning`.
   - Rejects with `REQUIRES_REVIEW` if live state is missing (`OPERATIONAL_STATE_MISSING`) or `committed_order_quantity` drops to zero or shifts materially (`PROCUREMENT_STALE`).

---

## 4. Concurrency, Double-Allocation Prevention & Idempotency

- **Transaction Serialization (`begin_immediate`)**: Every mutating approval/transition acquires SQLite `BEGIN IMMEDIATE` write locks (`busy_timeout=5000`, `WAL` mode on file-backed DBs, `PRAGMA foreign_keys=ON`).
- **Optimistic Locking (`ConcurrencyService`, `backend/app/services/concurrency_service.py`)**: All workflow mutations verify `WorkflowRecord.version == expected_version` and perform atomic `UPDATE ... WHERE version = expected_version`, incrementing `version` and emitting `AuditAction.WORKFLOW_CONFLICT` (`409 Conflict`) if lost updates occur.
- **Unique Active Reservation (`InventoryReservation`)**: Backed by a unique constraint (`uq_reservation_active_workflow`) and net availability subtraction during revalidation, two managers racing to approve the same workflow or overlapping donor batch proposals yield exactly `["APPROVED", "CONFLICT"]`.
- **Idempotency (`IdempotencyService`, `backend/app/services/idempotency_service.py`)**: State-changing workflow endpoints require `Idempotency-Key`, storing canonical SHA-256 `request_fingerprint` hashes inside `idempotency_records`. Exact retries replay the persisted `200 OK` JSON response safely without duplicate reservations or audit records; key reuse with a modified payload fails with `409 Conflict` (`IDEMPOTENCY_CONFLICT`). Expired idempotency keys are safely purged inside the active `BEGIN IMMEDIATE` lock.

---

## 5. Simulator Reset Governance

`POST /api/v1/simulator/reset` (`ADMIN` only, CSRF protected, audited via `AuditAction.SIMULATOR_RESET`) resets simulated operational state, reservations, idempotency cache, approval decisions, and workflows (`simulator_service.py`), **strictly preserving `users`, `user_sessions`, and all historical `audit_log_entries`**, and appends a new tamper-evident reset audit event.
