from enum import StrEnum


class UserRole(StrEnum):
    """Strict application RBAC roles matching Section 7 + isolated public demo identities."""

    VIEWER = "VIEWER"
    DEMO_REVIEWER = "DEMO_REVIEWER"
    DEMO_VIEWER = "DEMO_VIEWER"
    DEMO_PHARMACIST = "DEMO_PHARMACIST"
    DEMO_SUPPLY_MANAGER = "DEMO_SUPPLY_MANAGER"
    DEMO_ADMIN = "DEMO_ADMIN"
    PHARMACIST = "PHARMACIST"
    SUPPLY_MANAGER = "SUPPLY_MANAGER"
    ADMIN = "ADMIN"


DEMO_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.DEMO_REVIEWER,
        UserRole.DEMO_VIEWER,
        UserRole.DEMO_PHARMACIST,
        UserRole.DEMO_SUPPLY_MANAGER,
        UserRole.DEMO_ADMIN,
    }
)


class Permission(StrEnum):
    """Central fine-grained permissions evaluated server-side (deny by default)."""

    DASHBOARD_READ = "dashboard.read"
    INVENTORY_READ = "inventory.read"
    FORECASTS_READ = "forecasts.read"
    EXPIRY_READ = "expiry.read"
    REDISTRIBUTION_READ = "redistribution.read"
    PROCUREMENT_READ = "procurement.read"
    EXPLANATIONS_READ = "explanations.read"
    REPORTS_READ = "reports.read"
    SIMULATIONS_READ = "simulations.read"
    SIMULATIONS_RUN = "simulations.run"
    NETWORK_READ = "network.read"
    SETTINGS_READ = "settings.read"

    TRANSFER_REQUESTS_CREATE = "transfer_requests.create"
    FACILITY_INVENTORY_REVIEW = "facility_inventory.review"
    TRANSFER_RECEIPT_CONFIRM = "transfer_receipt.confirm"
    ASSIGNED_FACILITY_DATA_READ = "assigned_facility.data.read"

    REDISTRIBUTION_APPROVE = "redistribution.approve"
    REDISTRIBUTION_REJECT = "redistribution.reject"
    REDISTRIBUTION_DISPATCH = "redistribution.dispatch"
    PROCUREMENT_APPROVE = "procurement.approve"
    PROCUREMENT_REJECT = "procurement.reject"
    PROCUREMENT_SIMULATED_ORDER = "procurement.simulated_order"
    PROCUREMENT_SIMULATED_RECEIVE = "procurement.simulated_receive"
    WORKFLOW_READ = "workflow.read"
    NETWORK_APPROVAL_REVIEW = "network_approval.review"

    USERS_CREATE = "users.create"
    USERS_READ = "users.read"
    USERS_UPDATE = "users.update"
    USERS_DEACTIVATE = "users.deactivate"
    USER_SESSIONS_REVOKE = "users.sessions.revoke"
    REGISTRATION_REVIEW = "registrations.review"
    SETTINGS_UPDATE = "settings.update"
    SIMULATOR_RESET = "simulator.reset"
    AUDIT_READ = "audit.read"
    AUDIT_VERIFY = "audit.verify"


_VIEWER_PERMS: frozenset[Permission] = frozenset(
    {
        Permission.DASHBOARD_READ,
        Permission.INVENTORY_READ,
        Permission.FORECASTS_READ,
        Permission.EXPIRY_READ,
        Permission.REDISTRIBUTION_READ,
        Permission.PROCUREMENT_READ,
        Permission.EXPLANATIONS_READ,
        Permission.REPORTS_READ,
        Permission.SIMULATIONS_READ,
        Permission.NETWORK_READ,
        Permission.SETTINGS_READ,
    }
)

_PHARMACIST_PERMS: frozenset[Permission] = _VIEWER_PERMS | frozenset(
    {
        Permission.TRANSFER_REQUESTS_CREATE,
        Permission.FACILITY_INVENTORY_REVIEW,
        Permission.TRANSFER_RECEIPT_CONFIRM,
        Permission.ASSIGNED_FACILITY_DATA_READ,
        Permission.WORKFLOW_READ,
        Permission.SIMULATIONS_RUN,
    }
)

_SUPPLY_MANAGER_PERMS: frozenset[Permission] = _VIEWER_PERMS | frozenset(
    {
        Permission.REDISTRIBUTION_APPROVE,
        Permission.REDISTRIBUTION_REJECT,
        Permission.REDISTRIBUTION_DISPATCH,
        Permission.PROCUREMENT_APPROVE,
        Permission.PROCUREMENT_REJECT,
        Permission.PROCUREMENT_SIMULATED_ORDER,
        Permission.PROCUREMENT_SIMULATED_RECEIVE,
        Permission.WORKFLOW_READ,
        Permission.NETWORK_APPROVAL_REVIEW,
        Permission.SIMULATIONS_RUN,
    }
)

_ADMIN_PERMS: frozenset[Permission] = _VIEWER_PERMS | frozenset(
    {
        Permission.WORKFLOW_READ,
        Permission.USERS_CREATE,
        Permission.USERS_READ,
        Permission.USERS_UPDATE,
        Permission.USERS_DEACTIVATE,
        Permission.USER_SESSIONS_REVOKE,
        Permission.REGISTRATION_REVIEW,
        Permission.SETTINGS_UPDATE,
        Permission.SIMULATOR_RESET,
        Permission.AUDIT_READ,
        Permission.AUDIT_VERIFY,
    }
)

_DEMO_REVIEWER_PERMS: frozenset[Permission] = _VIEWER_PERMS | frozenset(
    {
        Permission.WORKFLOW_READ,
        Permission.SIMULATIONS_RUN,
    }
)

ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.VIEWER: _VIEWER_PERMS,
    UserRole.DEMO_REVIEWER: _DEMO_REVIEWER_PERMS,
    UserRole.DEMO_VIEWER: _VIEWER_PERMS,
    UserRole.DEMO_PHARMACIST: _PHARMACIST_PERMS,
    UserRole.DEMO_SUPPLY_MANAGER: _SUPPLY_MANAGER_PERMS,
    UserRole.DEMO_ADMIN: _ADMIN_PERMS,
    UserRole.PHARMACIST: _PHARMACIST_PERMS,
    UserRole.SUPPLY_MANAGER: _SUPPLY_MANAGER_PERMS,
    UserRole.ADMIN: _ADMIN_PERMS,
}


def is_demo_role(role: str | UserRole) -> bool:
    """Return True strictly for ephemeral public demo identities."""
    parsed = parse_role_strict(role)
    return parsed in DEMO_ROLES if parsed is not None else False


def is_admin_role(role: str | UserRole) -> bool:
    """Return True for production ADMIN or sandboxed DEMO_ADMIN."""
    parsed = parse_role_strict(role)
    return parsed in (UserRole.ADMIN, UserRole.DEMO_ADMIN)


def is_manager_role(role: str | UserRole) -> bool:
    """Return True for SUPPLY_MANAGER or sandboxed DEMO_SUPPLY_MANAGER."""
    parsed = parse_role_strict(role)
    return parsed in (UserRole.SUPPLY_MANAGER, UserRole.DEMO_SUPPLY_MANAGER)


def is_pharmacist_role(role: str | UserRole) -> bool:
    """Return True for facility-scoped PHARMACIST or DEMO_PHARMACIST."""
    parsed = parse_role_strict(role)
    return parsed in (UserRole.PHARMACIST, UserRole.DEMO_PHARMACIST)


def is_viewer_role(role: str | UserRole) -> bool:
    """Return True for read-only viewer roles (including DEMO_VIEWER/DEMO_REVIEWER)."""
    parsed = parse_role_strict(role)
    return parsed in (UserRole.VIEWER, UserRole.DEMO_VIEWER, UserRole.DEMO_REVIEWER)


class AuthorizationError(PermissionError):
    """Raised when user status, role, permission, or facility scope check fails."""


class FacilityAccessError(AuthorizationError):
    """Raised when a facility-scoped user accesses another restricted facility."""


def parse_role_strict(role_value: str | UserRole) -> UserRole | None:
    """Safely parse role string; unknown values return None (deny by default)."""
    if isinstance(role_value, UserRole):
        return role_value
    try:
        return UserRole(role_value)
    except ValueError:
        return None


def has_permission(
    *,
    role: str | UserRole,
    is_active: bool,
    permission: Permission,
) -> bool:
    """Central deny-by-default permission check."""
    if not is_active:
        return False
    parsed_role = parse_role_strict(role)
    if parsed_role is None:
        return False
    return permission in ROLE_PERMISSIONS[parsed_role]


def enforce_facility_access(
    *,
    role: UserRole,
    assigned_facility_id: str | None,
    target_facility_ids: tuple[str, ...],
) -> None:
    """Enforce facility boundaries: PHARMACIST & DEMO_PHARMACIST access only assigned facility."""
    if not is_pharmacist_role(role):
        if (
            is_viewer_role(role)
            and assigned_facility_id is not None
            and assigned_facility_id not in target_facility_ids
        ):
            raise FacilityAccessError(
                f"Scoped viewer {assigned_facility_id!r} cannot access {target_facility_ids!r}."
            )
        return

    # PHARMACIST and DEMO_PHARMACIST strictly bounded to assigned facility
    if assigned_facility_id is None or assigned_facility_id not in target_facility_ids:
        raise FacilityAccessError(
            f"Facility-scoped pharmacist ({assigned_facility_id!r}) lacks access to "
            f"{target_facility_ids!r}."
        )


PERMISSION_CATALOG: tuple[tuple[str, Permission, str], ...] = (
    (
        "View regional dashboard & timeseries",
        Permission.DASHBOARD_READ,
        "Regional read (scoped for Pharmacist)",
    ),
    (
        "View inventory & FEFO batches",
        Permission.INVENTORY_READ,
        "Facility-scoped for Pharmacist",
    ),
    (
        "Run & inspect demand forecasts",
        Permission.FORECASTS_READ,
        "Facility-scoped for Pharmacist",
    ),
    (
        "View expiry & wastage analysis",
        Permission.EXPIRY_READ,
        "Facility-scoped for Pharmacist",
    ),
    (
        "Confirm transfer receipt / request transfer",
        Permission.TRANSFER_REQUESTS_CREATE,
        "Facility-scoped to assigned facility",
    ),
    (
        "Approve / reject / dispatch transfers",
        Permission.REDISTRIBUTION_APPROVE,
        "Separation of duties enforced",
    ),
    (
        "Approve / order / receive procurement",
        Permission.PROCUREMENT_APPROVE,
        "Supply Manager authority",
    ),
    (
        "Run isolated Digital Twin simulations",
        Permission.SIMULATIONS_RUN,
        "Read-only scenarios, never mutates DB",
    ),
    (
        "Inspect & export regional reports",
        Permission.REPORTS_READ,
        "Scoped per caller RBAC",
    ),
    (
        "Review user access requests (approve/reject)",
        Permission.REGISTRATION_REVIEW,
        "Demo Admin restricted to own sandbox",
    ),
    (
        "Manage users, roles & revoke sessions",
        Permission.USERS_UPDATE,
        "Demo Admin restricted to own sandbox",
    ),
    (
        "Inspect & verify tamper-evident audit chain",
        Permission.AUDIT_VERIFY,
        "Administrator & Auditor only",
    ),
    (
        "Update engine settings & reset workspace",
        Permission.SETTINGS_UPDATE,
        "Demo Admin resets own sandbox only",
    ),
)
