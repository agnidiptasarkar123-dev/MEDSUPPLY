from enum import StrEnum


class UserRole(StrEnum):
    """Strict application RBAC roles matching Section 7."""

    VIEWER = "VIEWER"
    PHARMACIST = "PHARMACIST"
    SUPPLY_MANAGER = "SUPPLY_MANAGER"
    ADMIN = "ADMIN"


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
        Permission.SETTINGS_UPDATE,
        Permission.SIMULATOR_RESET,
        Permission.AUDIT_READ,
        Permission.AUDIT_VERIFY,
    }
)

ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.VIEWER: _VIEWER_PERMS,
    UserRole.PHARMACIST: _PHARMACIST_PERMS,
    UserRole.SUPPLY_MANAGER: _SUPPLY_MANAGER_PERMS,
    UserRole.ADMIN: _ADMIN_PERMS,
}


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
    """Enforce facility boundaries: PHARMACIST can access only assigned facility records."""
    if role in (UserRole.SUPPLY_MANAGER, UserRole.ADMIN, UserRole.VIEWER):
        if (
            role == UserRole.VIEWER
            and assigned_facility_id is not None
            and assigned_facility_id not in target_facility_ids
        ):
            raise FacilityAccessError(
                f"Scoped viewer {assigned_facility_id!r} cannot access {target_facility_ids!r}."
            )
        return

    # PHARMACIST strictly bounded to their assigned facility
    if assigned_facility_id is None or assigned_facility_id not in target_facility_ids:
        raise FacilityAccessError(
            f"Facility-scoped pharmacist ({assigned_facility_id!r}) lacks access to "
            f"{target_facility_ids!r}."
        )
