import math

from app.core.security.permissions import Permission, UserRole, has_permission, is_manager_role
from app.engine.reporting.domain import (
    AuthorisedReportScope,
    PaginationMeta,
    PaginationSpec,
    ReportFilter,
    ReportSnapshot,
)
from app.engine.reporting.snapshot import create_report_snapshot
from app.engine.reporting.validation import ReportingAuthorizationError


def resolve_authorised_scope(
    *,
    role: str | UserRole,
    is_active: bool,
    assigned_facility_id: str | None = None,
) -> AuthorisedReportScope:
    """Resolve strict RBAC and facility boundaries before any reporting query runs."""
    can_read_reports = has_permission(
        role=role, is_active=is_active, permission=Permission.REPORTS_READ
    )
    can_read_audit = has_permission(
        role=role, is_active=is_active, permission=Permission.AUDIT_READ
    )
    if not (can_read_reports or can_read_audit):
        raise ReportingAuthorizationError(
            "Actor lacks active permission to generate or view operational reports."
        )
    parsed_role = UserRole(role) if isinstance(role, str) else role
    return AuthorisedReportScope(
        role=parsed_role,
        is_active=is_active,
        assigned_facility_id=assigned_facility_id,
        allow_actor_role_details=can_read_audit or is_manager_role(parsed_role),
        allow_audit_details=can_read_audit,
    )


def validate_filter_against_scope(
    report_filter: ReportFilter,
    scope: AuthorisedReportScope | None,
) -> None:
    """Reject filter requests attempting to bypass assigned facility access bounds."""
    if scope is None:
        return
    if scope.assigned_facility_id is not None and report_filter.facility_ids:
        disallowed = tuple(
            fid for fid in report_filter.facility_ids if fid != scope.assigned_facility_id
        )
        if disallowed:
            raise ReportingAuthorizationError(
                f"Facility-scoped actor ({scope.assigned_facility_id!r}) cannot query "
                f"restricted facilities {disallowed!r}."
            )


def scope_report_snapshot(
    snapshot: ReportSnapshot,
    scope: AuthorisedReportScope | None,
) -> ReportSnapshot:
    """Restrict snapshot contents to authorised facility and audit boundaries before aggregation."""
    if scope is None:
        return snapshot

    audit_entries = snapshot.audit_entries if scope.allow_audit_details else ()
    if scope.assigned_facility_id is None:
        if scope.allow_audit_details:
            return snapshot
        return create_report_snapshot(
            snapshot_id=snapshot.metadata.report_snapshot_id,
            as_of_date=snapshot.metadata.as_of_date,
            reporting_period_start=snapshot.metadata.reporting_period_start,
            reporting_period_end=snapshot.metadata.reporting_period_end,
            facilities=snapshot.facilities,
            medicines=snapshot.medicines,
            forecasts=snapshot.forecasts,
            batches=snapshot.batches,
            expiry_summaries=snapshot.expiry_summaries,
            expiry_observations=snapshot.expiry_observations,
            inventory_observations=snapshot.inventory_observations,
            consumption_histories=snapshot.consumption_histories,
            transit_links=snapshot.transit_links,
            redistribution_summaries=snapshot.redistribution_summaries,
            suppliers=snapshot.suppliers,
            supplier_deliveries=snapshot.supplier_deliveries,
            supplier_shares=snapshot.supplier_shares,
            inbound_shipments=snapshot.inbound_shipments,
            procurement_summaries=snapshot.procurement_summaries,
            route_disruption_observations=snapshot.route_disruption_observations,
            explanations=snapshot.explanations,
            workflows=snapshot.workflows,
            decisions=snapshot.decisions,
            audit_entries=(),
            audit_verification=snapshot.audit_verification,
            digital_twin_results=snapshot.digital_twin_results,
            digital_twin_comparisons=snapshot.digital_twin_comparisons,
            network_report=snapshot.network_report,
            source_fingerprints=snapshot.metadata.source_fingerprints,
            source_contract_versions=snapshot.metadata.source_contract_versions,
        )

    target_fac = scope.assigned_facility_id
    scoped_facilities = tuple(f for f in snapshot.facilities if f.facility_id == target_fac)
    if not scoped_facilities:
        raise ReportingAuthorizationError(
            f"Assigned facility {target_fac!r} is absent from authorised snapshot scope."
        )

    scoped_forecasts = tuple(f for f in snapshot.forecasts if f.facility_id == target_fac)
    scoped_batches = tuple(b for b in snapshot.batches if b.facility_id == target_fac)
    scoped_expiry_sums = tuple(e for e in snapshot.expiry_summaries if e.facility_id == target_fac)
    scoped_expiry_obs = tuple(
        e for e in snapshot.expiry_observations if e.facility_id == target_fac
    )
    scoped_inv_obs = tuple(
        i for i in snapshot.inventory_observations if i.facility_id == target_fac
    )
    scoped_cons = tuple(c for c in snapshot.consumption_histories if c.facility_id == target_fac)
    scoped_links = tuple(
        lnk
        for lnk in snapshot.transit_links
        if lnk.from_facility_id == target_fac and lnk.to_facility_id == target_fac
    )
    scoped_deliveries = tuple(
        d for d in snapshot.supplier_deliveries if d.facility_id == target_fac
    )
    scoped_inbound = tuple(s for s in snapshot.inbound_shipments if s.facility_id == target_fac)
    scoped_expl = tuple(e for e in snapshot.explanations if e.facility_id == target_fac)
    scoped_workflows = tuple(
        w
        for w in snapshot.workflows
        if w.facility_id == target_fac or w.to_facility_id == target_fac
    )
    allowed_wf_ids = {w.workflow_id for w in scoped_workflows}
    scoped_decisions = tuple(
        d
        for d in snapshot.decisions
        if d.facility_id == target_fac or d.workflow_id in allowed_wf_ids
    )
    scoped_audit = tuple(a for a in audit_entries if a.facility_id == target_fac)
    return create_report_snapshot(
        snapshot_id=f"{snapshot.metadata.report_snapshot_id}-SCOPE-{target_fac}",
        as_of_date=snapshot.metadata.as_of_date,
        reporting_period_start=snapshot.metadata.reporting_period_start,
        reporting_period_end=snapshot.metadata.reporting_period_end,
        facilities=scoped_facilities,
        medicines=snapshot.medicines,
        forecasts=scoped_forecasts,
        batches=scoped_batches,
        expiry_summaries=scoped_expiry_sums,
        expiry_observations=scoped_expiry_obs,
        inventory_observations=scoped_inv_obs,
        consumption_histories=scoped_cons,
        transit_links=scoped_links,
        redistribution_summaries=(),
        suppliers=snapshot.suppliers,
        supplier_deliveries=scoped_deliveries,
        supplier_shares=snapshot.supplier_shares,
        inbound_shipments=scoped_inbound,
        procurement_summaries=(),
        route_disruption_observations=(),
        explanations=scoped_expl,
        workflows=scoped_workflows,
        decisions=scoped_decisions,
        audit_entries=scoped_audit,
        audit_verification=snapshot.audit_verification,
        digital_twin_results=(),
        digital_twin_comparisons=(),
        network_report=None,
        source_fingerprints=snapshot.metadata.source_fingerprints,
        source_contract_versions=snapshot.metadata.source_contract_versions,
    )


def facility_allowed(facility_id: str, report_filter: ReportFilter) -> bool:
    """Return whether a facility ID passes filter criteria."""
    return not report_filter.facility_ids or facility_id in report_filter.facility_ids


def medicine_allowed(medicine_id: str, report_filter: ReportFilter) -> bool:
    """Return whether a medicine ID passes filter criteria."""
    return not report_filter.medicine_ids or medicine_id in report_filter.medicine_ids


def supplier_allowed(supplier_id: str | None, report_filter: ReportFilter) -> bool:
    """Return whether an optional supplier ID passes filter criteria."""
    if not report_filter.supplier_ids:
        return True
    return supplier_id is not None and supplier_id in report_filter.supplier_ids


def paginate_sequence[RowT](
    items: tuple[RowT, ...],
    pagination: PaginationSpec | None = None,
) -> tuple[tuple[RowT, ...], PaginationMeta]:
    """Slice a deterministically sorted tuple without duplicating items across pages."""
    spec = pagination or PaginationSpec()
    total_items = len(items)
    total_pages = max(1, math.ceil(total_items / spec.page_size)) if total_items > 0 else 0
    start_idx = (spec.page - 1) * spec.page_size
    end_idx = start_idx + spec.page_size
    sliced = items[start_idx:end_idx] if total_items > 0 and start_idx < total_items else ()
    return (
        sliced,
        PaginationMeta(
            page=spec.page,
            page_size=spec.page_size,
            total_items=total_items,
            total_pages=total_pages,
            has_next=spec.page < total_pages,
            has_previous=spec.page > 1 and total_items > 0,
        ),
    )
