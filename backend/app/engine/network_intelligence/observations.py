import datetime
from dataclasses import dataclass
from typing import Literal

from app.engine.network_intelligence.domain import (
    ExpiryObservationRecord,
    HistoricalInventoryObservation,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    NetworkSnapshotMetadata,
    RouteDisruptionObservation,
    SanitisedWorkflowEvent,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
    WindowMetrics,
)
from app.engine.network_intelligence.validation import (
    NetworkIntelligenceValidationError,
    compute_canonical_sha256,
    validate_positive_int,
)


@dataclass(frozen=True, slots=True)
class WindowBounds:
    """Inclusive calendar window `[start_date, end_date]` anchored at ``as_of_date``."""

    name: str
    days: int
    start_date: datetime.date
    end_date: datetime.date


def resolve_analysis_windows(
    *,
    snapshot: NetworkAnalysisSnapshot,
    config: NetworkAnalysisConfig,
) -> tuple[WindowBounds, WindowBounds, WindowBounds]:
    """Resolve short (30d), medium (60d), and main (90d) inclusive windows clamped by snapshot."""
    as_of = snapshot.metadata.as_of_date

    def _bound(name: str, days: int) -> WindowBounds:
        start = as_of - datetime.timedelta(days=days - 1)
        return WindowBounds(name=name, days=days, start_date=start, end_date=as_of)

    return (
        _bound("short", config.short_window_days),
        _bound("medium", config.medium_window_days),
        _bound("main", config.main_window_days),
    )


def compute_window_metrics(
    *,
    window: WindowBounds,
    observed_dates: list[datetime.date] | tuple[datetime.date, ...],
    expected_series_count: int = 1,
) -> WindowMetrics:
    """Compute exact calendar-date completeness stats without treating missing days as zero."""
    series = validate_positive_int(expected_series_count, "expected_series_count")
    in_window = [d for d in observed_dates if window.start_date <= d <= window.end_date]
    expected_count = window.days * series
    actual_count = len(in_window)
    missing = max(0, expected_count - actual_count)
    coverage = min(1.0, actual_count / expected_count) if expected_count > 0 else 0.0
    return WindowMetrics(
        window_name=window.name,
        window_days=window.days,
        window_start_date=window.start_date,
        window_end_date=window.end_date,
        expected_observation_count=expected_count,
        actual_observation_count=actual_count,
        missing_observations=missing,
        coverage_ratio=round(coverage, 6),
        earliest_observation_date=min(in_window) if in_window else None,
        latest_observation_date=max(in_window) if in_window else None,
    )


def build_snapshot_fingerprint(snapshot: NetworkAnalysisSnapshot) -> str:
    """Compute canonical SHA-256 fingerprint over sorted snapshot entities & provenance."""
    payload = {
        "snapshot_id": snapshot.metadata.snapshot_id,
        "as_of_date": snapshot.metadata.as_of_date,
        "observation_start_date": snapshot.metadata.observation_start_date,
        "observation_end_date": snapshot.metadata.observation_end_date,
        "source_fingerprints": snapshot.metadata.source_fingerprints,
        "facility_ids": sorted(f.facility_id for f in snapshot.facilities),
        "medicine_ids": sorted(m.medicine_id for m in snapshot.medicines),
        "supplier_ids": sorted(s.supplier_id for s in snapshot.suppliers),
        "link_ids": sorted(t.link_id for t in snapshot.transit_links),
        "inventory_observation_ids": sorted(
            o.observation_id for o in snapshot.inventory_observations
        ),
        "forecast_pairs": sorted((f.facility_id, f.medicine_id) for f in snapshot.forecasts),
        "batch_ids": sorted(b.batch_id for b in snapshot.batches),
        "delivery_ids": sorted(d.observation_id for d in snapshot.supplier_deliveries),
        "share_ids": sorted(s.share_id for s in snapshot.supplier_shares),
        "route_disruption_ids": sorted(
            r.observation_id for r in snapshot.route_disruption_observations
        ),
        "expiry_observation_ids": sorted(e.observation_id for e in snapshot.expiry_observations),
        "workflow_event_ids": sorted(w.event_id for w in snapshot.workflow_events),
        "dt_result_run_ids": sorted(r.provenance.run_id for r in snapshot.digital_twin_results),
    }
    return compute_canonical_sha256(payload, prefix="NETSNAP")


def attach_canonical_snapshot_fingerprint(
    snapshot: NetworkAnalysisSnapshot,
) -> NetworkAnalysisSnapshot:
    """Return a validated copy of ``snapshot`` with its canonical SHA-256 fingerprint set."""
    fp = build_snapshot_fingerprint(snapshot)
    if snapshot.metadata.snapshot_fingerprint and snapshot.metadata.snapshot_fingerprint != fp:
        raise NetworkIntelligenceValidationError(
            "Provided snapshot_fingerprint does not match canonical snapshot contents."
        )
    new_meta = NetworkSnapshotMetadata(
        snapshot_id=snapshot.metadata.snapshot_id,
        as_of_date=snapshot.metadata.as_of_date,
        observation_start_date=snapshot.metadata.observation_start_date,
        observation_end_date=snapshot.metadata.observation_end_date,
        source_fingerprints=dict(snapshot.metadata.source_fingerprints),
        source_contract_versions=dict(snapshot.metadata.source_contract_versions),
        contract_version=snapshot.metadata.contract_version,
        snapshot_fingerprint=fp,
    )
    return snapshot.model_copy(update={"metadata": new_meta})


def adapt_sanitised_workflow_event(
    *,
    event_id: str,
    workflow_id: str,
    recommendation_type: Literal["TRANSFER", "PROCUREMENT"],
    facility_id: str,
    to_facility_id: str | None,
    medicine_id: str,
    action: str,
    previous_status: str | None,
    new_status: str,
    rejection_category: str | None,
    event_timestamp_iso: str,
) -> SanitisedWorkflowEvent:
    """Adapt Module 06 audit/workflow fields while stripping actor IDs, hashes, and secrets."""
    try:
        parsed_date = datetime.datetime.fromisoformat(
            event_timestamp_iso.replace("Z", "+00:00")
        ).date()
    except ValueError as exc:
        raise NetworkIntelligenceValidationError(
            f"Invalid Module 06 event_timestamp_iso {event_timestamp_iso!r}."
        ) from exc
    return SanitisedWorkflowEvent(
        event_id=event_id,
        workflow_id=workflow_id,
        recommendation_type=recommendation_type,
        facility_id=facility_id,
        to_facility_id=to_facility_id,
        medicine_id=medicine_id,
        action=action,
        previous_status=previous_status,
        new_status=new_status,
        rejection_category=rejection_category,
        event_date=parsed_date,
    )


def filter_inventory_observations_in_window(
    records: list[HistoricalInventoryObservation] | tuple[HistoricalInventoryObservation, ...],
    window: WindowBounds,
) -> tuple[HistoricalInventoryObservation, ...]:
    """Filter and deterministically sort inventory observations inside ``window``."""
    return tuple(
        sorted(
            (r for r in records if window.start_date <= r.observation_date <= window.end_date),
            key=lambda r: (r.observation_date, r.facility_id, r.medicine_id, r.observation_id),
        )
    )


def filter_deliveries_in_window(
    records: list[SupplierDeliveryObservation] | tuple[SupplierDeliveryObservation, ...],
    window: WindowBounds,
) -> tuple[SupplierDeliveryObservation, ...]:
    """Filter and deterministically sort supplier delivery records inside ``window``."""
    return tuple(
        sorted(
            (r for r in records if window.start_date <= r.actual_date <= window.end_date),
            key=lambda r: (r.actual_date, r.supplier_id, r.medicine_id, r.observation_id),
        )
    )


def filter_shares_in_window(
    records: list[SupplierSupplyShareRecord] | tuple[SupplierSupplyShareRecord, ...],
    window: WindowBounds,
) -> tuple[SupplierSupplyShareRecord, ...]:
    """Filter supplier supply-share records overlapping the analysis window."""
    return tuple(
        sorted(
            (
                r
                for r in records
                if r.observation_end_date >= window.start_date
                and r.observation_start_date <= window.end_date
            ),
            key=lambda r: (r.medicine_id, r.supplier_id, r.share_id),
        )
    )


def filter_route_disruptions_in_window(
    records: list[RouteDisruptionObservation] | tuple[RouteDisruptionObservation, ...],
    window: WindowBounds,
) -> tuple[RouteDisruptionObservation, ...]:
    """Filter and deterministically sort observed route disruptions inside ``window``."""
    return tuple(
        sorted(
            (r for r in records if window.start_date <= r.disruption_date <= window.end_date),
            key=lambda r: (r.disruption_date, r.transit_link_id, r.observation_id),
        )
    )


def filter_expiry_observations_in_window(
    records: list[ExpiryObservationRecord] | tuple[ExpiryObservationRecord, ...],
    window: WindowBounds,
) -> tuple[ExpiryObservationRecord, ...]:
    """Filter and deterministically sort observed wastage records inside ``window``."""
    return tuple(
        sorted(
            (r for r in records if window.start_date <= r.observation_date <= window.end_date),
            key=lambda r: (r.observation_date, r.facility_id, r.medicine_id, r.observation_id),
        )
    )


def filter_workflow_events_in_window(
    records: list[SanitisedWorkflowEvent] | tuple[SanitisedWorkflowEvent, ...],
    window: WindowBounds,
) -> tuple[SanitisedWorkflowEvent, ...]:
    """Filter and deterministically sort sanitised Module 06 events inside ``window``."""
    return tuple(
        sorted(
            (r for r in records if window.start_date <= r.event_date <= window.end_date),
            key=lambda r: (r.event_date, r.workflow_id, r.event_id),
        )
    )
