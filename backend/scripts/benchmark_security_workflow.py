"""Performance benchmark for Module 06 authentication, approvals, and 10k audit verification."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from app.core.security.jwt import JWTService
from app.core.security.passwords import PasswordService
from app.core.security.permissions import Permission, UserRole, has_permission
from app.models.user import User
from app.schemas.approvals import ApproveWorkflowRequest
from app.schemas.audit import AuditAction
from app.services.approval_service import (
    approve_procurement_workflow,
    approve_transfer_workflow,
)
from app.services.audit_service import append_audit_event, verify_audit_chain
from app.services.auth_service import authenticate_user, validate_active_session
from app.services.user_service import bootstrap_initial_admin, create_user
from tests.module06_helpers import (
    STRONG_PASS,
    make_temp_sqlite_db,
    make_test_settings,
    seed_procurement_and_state,
    seed_transfer_and_state,
)


def main() -> None:
    """Measure security, approval, concurrent locking, and 10k audit verification latencies."""
    _, _, factory = make_temp_sqlite_db()
    settings = make_test_settings()
    pw = PasswordService(time_cost=3, memory_cost_kib=65536, parallelism=2)
    jwt_svc = JWTService(settings)

    with factory() as s:
        adm = bootstrap_initial_admin(
            s, username="bench_adm", password=STRONG_PASS, password_service=pw, request_id="B0"
        )
        mgr_v = create_user(
            s,
            actor=adm,
            username="bench_mgr",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=pw,
            request_id="B1",
        )
        mgr2_v = create_user(
            s,
            actor=adm,
            username="bench_mgr2",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=pw,
            request_id="B2",
        )

    t_login0 = time.perf_counter()
    with factory() as s:
        _, _, tok = authenticate_user(
            s,
            username="bench_mgr",
            password=STRONG_PASS,
            password_service=pw,
            jwt_service=jwt_svc,
            request_id="B-L",
            ttl_minutes=15,
        )
    login_ms = (time.perf_counter() - t_login0) * 1000.0

    t_ses0 = time.perf_counter()
    with factory() as s:
        for _ in range(50):
            _ = validate_active_session(s, token=tok, jwt_service=jwt_svc)
    ses_ms = ((time.perf_counter() - t_ses0) / 50.0) * 1000.0

    t_perm0 = time.perf_counter()
    for _ in range(1000):
        _ = has_permission(
            role=UserRole.SUPPLY_MANAGER,
            is_active=True,
            permission=Permission.REDISTRIBUTION_APPROVE,
        )
    perm_ms = ((time.perf_counter() - t_perm0) / 1000.0) * 1000.0

    with factory() as s:
        mgr = s.get(User, mgr_v.id)
        assert mgr is not None
        wf_trf = seed_transfer_and_state(s)
        t_trf0 = time.perf_counter()
        _ = approve_transfer_workflow(
            s,
            actor=mgr,
            workflow_id=wf_trf.workflow_id,
            req=ApproveWorkflowRequest(
                source_recommendation_id=wf_trf.source_recommendation_id,
                reviewed_quantity=wf_trf.original_quantity,
                expected_version=1,
            ),
            idempotency_key="BENCH-T1",
            endpoint="POST:/approve",
            request_id="BT1",
        )
        trf_ms = (time.perf_counter() - t_trf0) * 1000.0

        wf_prc = seed_procurement_and_state(s)
        t_prc0 = time.perf_counter()
        _ = approve_procurement_workflow(
            s,
            actor=mgr,
            workflow_id=wf_prc.workflow_id,
            req=ApproveWorkflowRequest(
                source_recommendation_id=wf_prc.source_recommendation_id,
                reviewed_quantity=wf_prc.original_quantity,
                expected_version=1,
            ),
            idempotency_key="BENCH-P1",
            endpoint="POST:/prc-approve",
            request_id="BP1",
        )
        prc_ms = (time.perf_counter() - t_prc0) * 1000.0

        # Seed 10,000 audit entries cleanly and measure append & 10k verification
        t_app0 = time.perf_counter()
        for idx in range(100):
            append_audit_event(
                s,
                actor_user_id=adm.id,
                actor_role="ADMIN",
                action=AuditAction.USER_UPDATED,
                entity_type="Benchmark",
                entity_id=f"E-{idx}",
                previous_status=None,
                new_status="OK",
                reason="bench",
                request_id=f"BA-{idx}",
            )
        s.commit()
        append_ms = ((time.perf_counter() - t_app0) / 100.0) * 1000.0

        # Top up to >= 10,000 entries
        current_count = verify_audit_chain(s).total_entries_checked
        needed = max(0, 10000 - current_count)
        for idx in range(needed):
            append_audit_event(
                s,
                actor_user_id=adm.id,
                actor_role="ADMIN",
                action=AuditAction.USER_UPDATED,
                entity_type="Benchmark",
                entity_id=f"BULK-{idx}",
                previous_status=None,
                new_status="OK",
                reason="bulk",
                request_id=f"BR-{idx}",
            )
        s.commit()

        t_ver0 = time.perf_counter()
        ver_res = verify_audit_chain(s)
        verify_10k_ms = (time.perf_counter() - t_ver0) * 1000.0

        # Concurrent approval simulation
        wf_conc = seed_transfer_and_state(s)
        wf_conc_id = wf_conc.workflow_id
        wf_conc_rec = wf_conc.source_recommendation_id

    def _conc_call(uid: str, idem: str) -> str:
        with factory() as sc:
            u = sc.get(User, uid)
            assert u is not None
            try:
                r = approve_transfer_workflow(
                    sc,
                    actor=u,
                    workflow_id=wf_conc_id,
                    req=ApproveWorkflowRequest(
                        source_recommendation_id=wf_conc_rec,
                        reviewed_quantity=40,
                        expected_version=1,
                    ),
                    idempotency_key=idem,
                    endpoint=f"POST:/approve/{wf_conc_id}",
                    request_id=idem,
                )
                return r.new_status
            except Exception:
                return "CONFLICT"

    t_c0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=2) as pool:
        c1 = pool.submit(_conc_call, mgr_v.id, "C-1")
        c2 = pool.submit(_conc_call, mgr2_v.id, "C-2")
        c_res = sorted([c1.result(), c2.result()])
    conc_ms = (time.perf_counter() - t_c0) * 1000.0

    print(f"Login verification (Argon2id + session + audit): {login_ms:.2f} ms")
    print(f"Active session + JWT validation avg: {ses_ms:.3f} ms")
    print(f"Permission registry lookup avg: {perm_ms:.5f} ms")
    print(f"Transfer approval + revalidation + reservation + audit: {trf_ms:.2f} ms")
    print(f"Procurement approval + Module 04 revalidation + audit: {prc_ms:.2f} ms")
    print(f"Audit append avg: {append_ms:.3f} ms")
    print(
        f"Audit chain verification ({ver_res.total_entries_checked} entries, "
        f"verified={ver_res.verified}): {verify_10k_ms:.2f} ms"
    )
    print(f"Concurrent dual-manager approval race ({c_res}): {conc_ms:.2f} ms")


if __name__ == "__main__":
    main()
