from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.migrations.runner import begin_immediate
from app.models.approval_decision import ApprovalDecision
from app.models.audit_log import AuditLogEntry
from app.models.idempotency import IdempotencyRecord
from app.models.regional_platform import (
    GeneratedReportRecord,
    RegionalStateRecord,
    SimulationRunRecord,
)
from app.models.user import User
from app.models.workflow import (
    InventoryReservation,
    SimulatedOperationalState,
    WorkflowRecord,
)
from app.schemas.audit import AuditAction
from app.schemas.platform import PlatformSettingsConfig
from app.schemas.workflow import SimulatorResetResponse
from app.services.audit_service import append_audit_event
from app.services.demo_seed_service import (
    DEMO_SEED,
    REGIONAL_STATE_KEY,
    build_seeded_regional_world,
    sync_operational_state_and_seed_workflows,
)


def reset_simulator_workflows(
    session: Session,
    *,
    admin_user: User,
    reason: str,
    request_id: str,
    reseed_demo: bool = False,
) -> SimulatorResetResponse:
    """Clear simulated workflows/reservations/states while strictly preserving audit history."""
    begin_immediate(session)
    audit_count_before = int(session.scalar(select(func.count()).select_from(AuditLogEntry)) or 0)

    res_deleted = int(getattr(session.execute(delete(InventoryReservation)), "rowcount", 0) or 0)
    _ = session.execute(delete(IdempotencyRecord))
    _ = session.execute(delete(ApprovalDecision))
    wf_deleted = int(getattr(session.execute(delete(WorkflowRecord)), "rowcount", 0) or 0)
    _ = session.execute(delete(SimulatedOperationalState))
    _ = session.execute(delete(SimulationRunRecord))
    _ = session.execute(delete(GeneratedReportRecord))
    _ = session.execute(delete(RegionalStateRecord))

    demo_seeded = 0
    if reseed_demo:
        world = build_seeded_regional_world(seed=DEMO_SEED)
        settings = PlatformSettingsConfig()
        session.add(
            RegionalStateRecord(
                state_key=REGIONAL_STATE_KEY,
                seed=world.seed,
                as_of_date=world.as_of_date,
                snapshot_json=world.model_dump_json(),
                settings_json=settings.model_dump_json(),
                version=1,
            )
        )
        session.flush()
        demo_seeded = sync_operational_state_and_seed_workflows(
            session,
            world=world,
            settings=settings,
            seed_workflows=True,
        )

    append_audit_event(
        session,
        actor_user_id=admin_user.id,
        actor_role=admin_user.role,
        action=AuditAction.SIMULATOR_RESET,
        entity_type="SimulatorState",
        entity_id="GLOBAL_SIMULATOR",
        previous_status="ACTIVE",
        new_status="RESET",
        reason=reason,
        request_id=request_id,
        after_state={
            "workflows_cleared": wf_deleted,
            "reservations_cleared": res_deleted,
            "audit_entries_preserved": audit_count_before,
            "reseed_demo": reseed_demo,
            "demo_workflows_seeded": demo_seeded,
        },
    )
    session.commit()
    from app.services.platform_service import clear_bundle_cache

    clear_bundle_cache()
    return SimulatorResetResponse(
        workflows_cleared=wf_deleted,
        reservations_cleared=res_deleted,
        audit_entries_preserved=audit_count_before,
        demo_workflows_seeded=demo_seeded,
    )
