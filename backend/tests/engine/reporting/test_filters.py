import pytest
from app.core.security.permissions import UserRole
from app.engine.reporting import (
    PaginationSpec,
    ReportFilter,
    ReportingAuthorizationError,
    paginate_sequence,
    resolve_authorised_scope,
    scope_report_snapshot,
    validate_filter_against_scope,
)
from app.engine.reporting.filters import supplier_allowed

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_rbac_scope_resolution_filter_guard_and_pagination() -> None:
    # Inactive user rejected
    with pytest.raises(ReportingAuthorizationError):
        resolve_authorised_scope(role=UserRole.VIEWER, is_active=False)

    # PHARMACIST requires assigned_facility_id
    with pytest.raises(ValueError, match="assigned_facility_id"):
        resolve_authorised_scope(
            role=UserRole.PHARMACIST, is_active=True, assigned_facility_id=None
        )

    pharm_scope = resolve_authorised_scope(
        role=UserRole.PHARMACIST, is_active=True, assigned_facility_id="FAC-RECV"
    )
    assert pharm_scope.allow_audit_details is False

    # Filter targeting another facility raises ReportingAuthorizationError
    bad_filter = ReportFilter(facility_ids=("FAC-DONOR",))
    with pytest.raises(ReportingAuthorizationError):
        validate_filter_against_scope(bad_filter, pharm_scope)

    ok_filter = ReportFilter(facility_ids=("FAC-RECV",))
    validate_filter_against_scope(ok_filter, pharm_scope)

    snap = make_full_reporting_snapshot()
    scoped_snap = scope_report_snapshot(snap, pharm_scope)
    assert [f.facility_id for f in scoped_snap.facilities] == ["FAC-RECV"]
    assert all(f.facility_id == "FAC-RECV" for f in scoped_snap.forecasts)
    assert scoped_snap.audit_entries == ()

    # Missing assigned facility in snapshot raises ReportingAuthorizationError
    bad_pharm = resolve_authorised_scope(
        role=UserRole.PHARMACIST, is_active=True, assigned_facility_id="FAC-UNKNOWN"
    )
    with pytest.raises(ReportingAuthorizationError):
        scope_report_snapshot(snap, bad_pharm)

    # Supply manager has no assigned facility restriction, but audit details are stripped
    mgr_scope = resolve_authorised_scope(role=UserRole.SUPPLY_MANAGER, is_active=True)
    assert mgr_scope.allow_audit_details is False
    assert scope_report_snapshot(snap, mgr_scope).audit_entries == ()
    assert supplier_allowed(None, ReportFilter(supplier_ids=("SUP-1",))) is False

    # Admin gets audit details
    admin_scope = resolve_authorised_scope(role=UserRole.ADMIN, is_active=True)
    assert admin_scope.allow_audit_details is True
    assert scope_report_snapshot(snap, admin_scope) is snap

    # Deterministic non-overlapping pagination
    items = tuple(range(1, 12))
    p1, m1 = paginate_sequence(items, PaginationSpec(page=1, page_size=5))
    p2, m2 = paginate_sequence(items, PaginationSpec(page=2, page_size=5))
    p3, m3 = paginate_sequence(items, PaginationSpec(page=3, page_size=5))
    p4, m4 = paginate_sequence(items, PaginationSpec(page=4, page_size=5))
    assert p1 == (1, 2, 3, 4, 5) and m1.has_previous is False and m1.has_next is True
    assert p2 == (6, 7, 8, 9, 10) and m2.has_previous is True and m2.has_next is True
    assert p3 == (11,) and m3.has_next is False and m3.total_pages == 3
    assert p4 == () and m4.total_items == 11

    empty_items: tuple[int, ...] = ()
    pe, me = paginate_sequence(empty_items, PaginationSpec(page=1, page_size=5))
    assert pe == () and me.total_pages == 0 and me.has_next is False
