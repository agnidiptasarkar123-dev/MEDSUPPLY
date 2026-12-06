import os
import sys

from sqlalchemy import select

from app.core.config import SecuritySettings
from app.core.security.passwords import PasswordService
from app.core.security.permissions import UserRole
from app.db.session import initialize_database
from app.models.user import User
from app.services.demo_seed_service import ensure_regional_state_seeded
from app.services.user_service import bootstrap_initial_admin, create_user


def main() -> int:
    """Seed regional demo database with RBAC users from environment variables cleanly."""
    admin_user = os.environ.get("MEDSUPPLY_BOOTSTRAP_ADMIN_USER", "admin_demo").strip()
    admin_pass = os.environ.get("MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD", "")
    manager_pass = os.environ.get("MEDSUPPLY_DEMO_MANAGER_PASSWORD", admin_pass)
    pharm_a_pass = os.environ.get("MEDSUPPLY_DEMO_PHARM_A_PASSWORD", admin_pass)
    pharm_b_pass = os.environ.get("MEDSUPPLY_DEMO_PHARM_B_PASSWORD", admin_pass)
    viewer_pass = os.environ.get("MEDSUPPLY_DEMO_VIEWER_PASSWORD", admin_pass)

    if not admin_pass:
        sys.stderr.write("MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD must be provided in environment.\n")
        return 1

    settings = SecuritySettings.from_env()
    pw_service = PasswordService(
        min_length=settings.min_password_length,
        max_length=settings.max_password_length,
        time_cost=settings.argon2_time_cost,
        memory_cost_kib=settings.argon2_memory_cost_kib,
        parallelism=settings.argon2_parallelism,
    )
    _, session_factory = initialize_database(settings.database_url)
    with session_factory() as session:
        existing_admin = session.scalar(select(User).where(User.username == admin_user.lower()))
        if existing_admin is None:
            admin = bootstrap_initial_admin(
                session,
                username=admin_user,
                password=admin_pass,
                password_service=pw_service,
                request_id="CLI-SEED-ADMIN",
            )
        else:
            admin = existing_admin

        demo_accounts = (
            ("manager_demo", manager_pass, UserRole.SUPPLY_MANAGER, None),
            ("pharm_fac_a", pharm_a_pass, UserRole.PHARMACIST, "FAC-A"),
            ("pharm_fac_b", pharm_b_pass, UserRole.PHARMACIST, "FAC-B"),
            ("viewer_demo", viewer_pass, UserRole.VIEWER, None),
        )
        for uname, upass, role, fac_id in demo_accounts:
            exists = session.scalar(select(User).where(User.username == uname))
            if exists is None:
                create_user(
                    session,
                    actor=admin,
                    username=uname,
                    password=upass,
                    role=role,
                    assigned_facility_id=fac_id,
                    password_service=pw_service,
                    request_id=f"CLI-SEED-{uname.upper()}",
                )

        ensure_regional_state_seeded(session)
    sys.stdout.write("Regional simulator state and RBAC demo users ready.\n")
    return 0


if __name__ == "__main__":  # pragma: no cover — CLI entrypoint
    raise SystemExit(main())
