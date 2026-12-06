import datetime

from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.reporting.constants import (
    EpistemicClassification,
    ReportSourceModule,
)
from app.engine.reporting.domain import (
    MetricScalar,
    ReportConfig,
    ReportFilter,
    ReportMetric,
    ReportSnapshot,
    ReportSourceReference,
)
from app.engine.reporting.validation import compute_canonical_sha256


def build_source_reference(
    *,
    source_module: ReportSourceModule,
    entity_type: str,
    record_id: str,
    facility_id: str | None = None,
    medicine_id: str | None = None,
    batch_id: str | None = None,
    source_fingerprint: str | None = None,
    as_of_date: datetime.date | None = None,
) -> ReportSourceReference:
    """Construct an immutable traceable pointer to an upstream Module 01-08 record."""
    return ReportSourceReference(
        source_module=source_module,
        entity_type=entity_type,
        record_id=record_id,
        facility_id=facility_id,
        medicine_id=medicine_id,
        batch_id=batch_id,
        source_fingerprint=source_fingerprint,
        as_of_date=as_of_date,
    )


def build_report_metric(
    *,
    metric_name: str,
    value: MetricScalar,
    unit: str,
    evidence_classification: EpistemicClassification,
    source_module: ReportSourceModule,
    source_record_references: tuple[ReportSourceReference, ...],
    source_fingerprint: str,
    as_of_date: datetime.date,
    observation_period: str,
    confidence_status: ConfidenceStatus | None = None,
    data_quality_warnings: tuple[str, ...] = (),
    formula_or_aggregation_rule: str,
) -> ReportMetric:
    """Build a deterministic provenance-tagged KPI metric with a stable metric ID."""
    dedup_refs = tuple(
        sorted(
            set_by_key := {
                (
                    r.source_module.value,
                    r.entity_type,
                    r.record_id,
                    r.facility_id or "",
                    r.medicine_id or "",
                    r.batch_id or "",
                ): r
                for r in source_record_references
            }
        )
    )
    ordered_refs = tuple(set_by_key[k] for k in dedup_refs)
    metric_id = compute_canonical_sha256(
        "MET",
        {
            "metric_name": metric_name,
            "unit": unit,
            "evidence_classification": evidence_classification.value,
            "source_module": source_module.value,
            "source_fingerprint": source_fingerprint,
            "as_of_date": as_of_date.isoformat(),
            "observation_period": observation_period,
            "value": value,
        },
        hex_length=16,
    )
    return ReportMetric(
        metric_id=metric_id,
        metric_name=metric_name,
        value=value,
        unit=unit,
        evidence_classification=evidence_classification,
        source_module=source_module,
        source_record_references=ordered_refs,
        source_fingerprint=source_fingerprint,
        as_of_date=as_of_date,
        observation_period=observation_period,
        confidence_status=confidence_status,
        data_quality_warnings=tuple(sorted(set(data_quality_warnings))),
        formula_or_aggregation_rule=formula_or_aggregation_rule,
    )


def compute_snapshot_fingerprint(snapshot: ReportSnapshot) -> str:
    """Compute canonical SHA-256 fingerprint invariant to unordered collection permutations."""
    payload = {
        "snapshot_id": snapshot.metadata.report_snapshot_id,
        "as_of_date": snapshot.metadata.as_of_date.isoformat(),
        "period_start": snapshot.metadata.reporting_period_start.isoformat(),
        "period_end": snapshot.metadata.reporting_period_end.isoformat(),
        "source_fingerprints": snapshot.metadata.source_fingerprints,
        "facilities": sorted(f.facility_id for f in snapshot.facilities),
        "medicines": sorted((m.medicine_id, m.unit) for m in snapshot.medicines),
        "forecasts": sorted(
            (
                f.facility_id,
                f.medicine_id,
                f.usable_stock,
                f.risk_tier.value,
                f.confidence_status.value,
                round(f.forecast_daily_demand, 6) if f.forecast_daily_demand is not None else None,
            )
            for f in snapshot.forecasts
        ),
        "batches": sorted(
            (b.batch_id, b.facility_id, b.medicine_id, b.quantity, b.expiry_date.isoformat())
            for b in snapshot.batches
        ),
        "expiry_summaries": sorted(
            (
                e.facility_id,
                e.medicine_id,
                e.overall_expiry_status.value,
                round(e.total_projected_wastage, 6)
                if e.total_projected_wastage is not None
                else None,
            )
            for e in snapshot.expiry_summaries
        ),
        "expiry_observations": sorted(
            (
                eo.observation_id,
                eo.facility_id,
                eo.medicine_id,
                eo.batch_id,
                eo.observation_date.isoformat(),
                round(eo.observed_wastage_units, 6),
            )
            for eo in snapshot.expiry_observations
        ),
        "inventory_observations": sorted(
            (
                io.observation_id,
                io.facility_id,
                io.medicine_id,
                io.observation_date.isoformat(),
                io.usable_stock,
                io.stockout_status,
                round(io.unmet_demand_units, 6),
            )
            for io in snapshot.inventory_observations
        ),
        "proposals": sorted(
            (
                p.proposal_id,
                p.from_facility_id,
                p.to_facility_id,
                p.medicine_id,
                p.quantity,
            )
            for rs in snapshot.redistribution_summaries
            for p in rs.proposals
        ),
        "procurement": sorted(
            (
                s.suggestion_id,
                s.facility_id,
                s.medicine_id,
                s.scenarios.baseline_order_quantity,
                s.scenarios.committed_order_quantity,
                s.scenarios.conditional_order_quantity,
                s.procurement_action.value,
            )
            for ps in snapshot.procurement_summaries
            for s in ps.suggestions
        ),
        "suppliers": sorted(
            (s.supplier_id, s.medicine_id, s.lead_time_days) for s in snapshot.suppliers
        ),
        "supplier_deliveries": sorted(
            (sd.observation_id, sd.supplier_id, sd.delay_days, sd.quantity_delivered)
            for sd in snapshot.supplier_deliveries
        ),
        "supplier_shares": sorted(
            (ss.share_id, ss.supplier_id, ss.medicine_id, round(ss.supply_share, 6))
            for ss in snapshot.supplier_shares
        ),
        "workflows": sorted(
            (w.workflow_id, w.current_status, w.original_quantity, w.updated_date.isoformat())
            for w in snapshot.workflows
        ),
        "decisions": sorted(
            (d.decision_id, d.workflow_id, d.new_status, d.reviewed_quantity)
            for d in snapshot.decisions
        ),
        "audit_entries": sorted(
            (a.sequence_number, a.event_id, a.action) for a in snapshot.audit_entries
        ),
        "audit_verified": snapshot.audit_verification.verification_state.value,
        "dt_scenarios": sorted(
            (r.provenance.scenario_id, r.provenance.scenario_fingerprint)
            for r in snapshot.digital_twin_results
        ),
        "network_report_id": snapshot.network_report.report_id
        if snapshot.network_report is not None
        else None,
    }
    return compute_canonical_sha256("RSNAP", payload, hex_length=32)


def compute_config_fingerprint(config: ReportConfig) -> str:
    """Compute canonical SHA-256 fingerprint for ReportConfig."""
    return compute_canonical_sha256("RCFG", config.model_dump(mode="json"), hex_length=16)


def compute_report_fingerprint(
    *,
    snapshot_fingerprint: str,
    config_fingerprint: str,
    report_filter: ReportFilter,
    scope_key: str,
) -> str:
    """Compute canonical SHA-256 fingerprint identifying a generated regional report."""
    payload = {
        "snapshot_fingerprint": snapshot_fingerprint,
        "config_fingerprint": config_fingerprint,
        "filter": report_filter.model_dump(mode="json"),
        "scope_key": scope_key,
    }
    return compute_canonical_sha256("RPT", payload, hex_length=32)
