import os
import sys

from app.core.config import SecuritySettings
from app.core.security.passwords import PasswordService
from app.db.session import initialize_database
from app.services.user_service import bootstrap_initial_admin


def main() -> int:
    """Bootstrap initial administrator using env credentials without shipping default passwords."""
    username = os.environ.get("MEDSUPPLY_BOOTSTRAP_ADMIN_USER", "").strip()
    password = os.environ.get("MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD", "")
    if not username or not password:
        sys.stderr.write(
            "MEDSUPPLY_BOOTSTRAP_ADMIN_USER and MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD must be set.\n"
        )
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
        admin = bootstrap_initial_admin(
            session,
            username=username,
            password=password,
            password_service=pw_service,
            request_id="CLI-BOOTSTRAP",
        )
    sys.stdout.write(f"Bootstrapped initial ADMIN user_id={admin.id} username={admin.username}\n")
    return 0


if __name__ == "__main__":  # pragma: no cover — CLI entrypoint
    raise SystemExit(main())
