import datetime
import hashlib
from dataclasses import dataclass

from app.engine.decision_intelligence.domain import (
    EpistemicCategory,
    EvidenceBundle,
    ExpiryExplanationInput,
    ExplanationType,
    FactScalar,
    NetworkExplanationInput,
    ProcurementExplanationInput,
    RedistributionExplanationInput,
    SourceModule,
    SourceReference,
    StockoutExplanationInput,
)
from app.engine.decision_intelligence.fact_registry import FactRegistry
from app.engine.decision_intelligence.provenance import build_provenance
from app.engine.expiry.domain import BatchExpiryResult, ExpiryRiskTier
from app.engine.forecasting.domain import ConfidenceStatus, ForecastResponse


@dataclass(frozen=True, slots=True)
class ExtractedEvidence:
    """Internal container combining normalized ``EvidenceBundle`` and ``FactRegistry``."""

    bundle: EvidenceBundle
    registry: FactRegistry
    primary_facility_id: str
    primary_medicine_id: str
    primary_batch_id: str | None


def _build_explanation_id(
    *,
    explanation_type: ExplanationType,
    recommendation_id: str,
    snapshot_date: datetime.date,
    fact_ids: tuple[str, ...],
) -> str:
    payload = "|".join(
        [explanation_type.value, recommendation_id, snapshot_date.isoformat(), *fact_ids]
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16].upper()
    return f"EXP-{digest}"


def _reg(
    registry: FactRegistry,
    *,
    source_module: SourceModule,
    entity_type: str,
    record_id: str,
    facility_id: str,
    medicine_id: str,
    batch_id: str | None = None,
    metric_name: str,
    display_label: str,
    value: FactScalar,
    unit: str,
    source_path: str,
    formula_or_rule: str,
    epistemic_category: EpistemicCategory,
    as_of_date: datetime.date,
    confidence_status: ConfidenceStatus,
) -> None:
    prov = build_provenance(
        source_module=source_module,
        source_entity_type=entity_type,
        source_record_id=record_id,
        facility_id=facility_id,
        medicine_id=medicine_id,
        batch_id=batch_id,
        metric_name=metric_name,
        source_path=source_path,
        formula_or_rule=formula_or_rule,
        epistemic_category=epistemic_category,
        as_of_date=as_of_date,
        confidence_status=confidence_status,
    )
    registry.register(
        display_label=display_label,
        typed_value=value,
        unit=unit,
        provenance=prov,
    )


def _register_forecast_facts(
    registry: FactRegistry,
    fc: ForecastResponse,
    *,
    rec_id: str,
) -> None:
    for metric_name, label, value, unit, path, rule, epistemic in (
        (
            "usable_stock",
            "Current usable inventory",
            fc.usable_stock,
            fc.unit,
            "ForecastResponse.usable_stock",
            "Sum of batch quantities where expiry_date >= as_of_date",
            EpistemicCategory.OBSERVED,
        ),
        (
            "expired_stock",
            "Expired inventory excluded",
            fc.expired_stock,
            fc.unit,
            "ForecastResponse.expired_stock",
            "Sum of batch quantities where expiry_date < as_of_date",
            EpistemicCategory.OBSERVED,
        ),
        (
            "forecast_daily_demand",
            "Forecast daily demand",
            fc.forecast_daily_demand,
            "units/day",
            "ForecastResponse.forecast_daily_demand",
            "Simple Exponential Smoothing with weekday deseasonalisation",
            EpistemicCategory.PROJECTED,
        ),
        (
            "days_of_cover",
            "Estimated days of cover",
            fc.days_of_cover,
            "days",
            "ForecastResponse.days_of_cover",
            "usable_stock / forecast_daily_demand",
            EpistemicCategory.PROJECTED,
        ),
        (
            "predicted_stockout_date",
            "Projected stockout date",
            fc.predicted_stockout_date,
            "none",
            "ForecastResponse.predicted_stockout_date",
            "as_of_date + floor(days_of_cover)",
            EpistemicCategory.PROJECTED,
        ),
        (
            "risk_tier",
            "Stockout risk tier",
            fc.risk_tier.value,
            "none",
            "ForecastResponse.risk_tier",
            "Risk tier classification from days_of_cover thresholds",
            EpistemicCategory.CALCULATED,
        ),
        (
            "observation_count",
            "Historical observation days",
            fc.observation_count,
            "days",
            "ForecastResponse.observation_count",
            "Valid consumption observation count within history window",
            EpistemicCategory.OBSERVED,
        ),
        (
            "demand_std",
            "Forecast residual standard deviation",
            fc.demand_std,
            "units/day",
            "ForecastResponse.demand_std",
            "In-sample one-step SES residual standard deviation",
            EpistemicCategory.CALCULATED,
        ),
    ):
        _reg(
            registry,
            source_module=SourceModule.MODULE_01_FORECASTING,
            entity_type="ForecastResponse",
            record_id=rec_id,
            facility_id=fc.facility_id,
            medicine_id=fc.medicine_id,
            metric_name=metric_name,
            display_label=label,
            value=value,
            unit=unit,
            source_path=path,
            formula_or_rule=rule,
            epistemic_category=epistemic,
            as_of_date=fc.as_of_date,
            confidence_status=fc.confidence_status,
        )


def extract_stockout_evidence(inp: StockoutExplanationInput) -> ExtractedEvidence:
    """Normalize Module 01 ``ForecastResponse`` into provenance-backed evidence."""
    fc = inp.forecast
    rec_id = (
        inp.recommendation_id
        or f"STK-{fc.facility_id}-{fc.medicine_id}-{fc.as_of_date.isoformat()}"
    )
    registry = FactRegistry()
    _register_forecast_facts(registry, fc, rec_id=rec_id)

    missing: list[str] = []
    if fc.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA:
        missing.append(
            f"Forecast confidence is INSUFFICIENT_DATA ({fc.observation_count} observations)."
        )
    if fc.forecast_daily_demand is None:
        missing.append("Forecast daily demand could not be calculated due to insufficient data.")

    refs = (
        SourceReference(
            source_module=SourceModule.MODULE_01_FORECASTING,
            entity_type="ForecastResponse",
            record_id=rec_id,
            facility_id=fc.facility_id,
            medicine_id=fc.medicine_id,
            as_of_date=fc.as_of_date,
            confidence_status=fc.confidence_status,
        ),
    )
    assumptions = (
        "Demand is projected from historical daily consumption via SES and weekday factors.",
        (
            f"Forecast covers {fc.forecast_horizon_days} day(s) forward from "
            f"{fc.as_of_date.isoformat()}."
        ),
    )
    facts = registry.facts
    exp_id = _build_explanation_id(
        explanation_type=ExplanationType.STOCKOUT,
        recommendation_id=rec_id,
        snapshot_date=fc.as_of_date,
        fact_ids=tuple(f.fact_id for f in facts),
    )
    bundle = EvidenceBundle(
        explanation_id=exp_id,
        recommendation_id=rec_id,
        explanation_type=ExplanationType.STOCKOUT,
        source_modules=(SourceModule.MODULE_01_FORECASTING,),
        source_record_references=refs,
        facts=facts,
        assumptions=assumptions,
        data_quality_warnings=fc.data_quality_warnings,
        confidence_statuses={SourceModule.MODULE_01_FORECASTING.value: fc.confidence_status},
        conflicting_checks=(),
        missing_evidence_items=tuple(missing),
        snapshot_date=fc.as_of_date,
    )
    return ExtractedEvidence(
        bundle=bundle,
        registry=registry,
        primary_facility_id=fc.facility_id,
        primary_medicine_id=fc.medicine_id,
        primary_batch_id=None,
    )


def extract_expiry_evidence(inp: ExpiryExplanationInput) -> ExtractedEvidence:
    """Normalize Module 02 ``BatchExpiryResult`` and optional cross-module records."""
    b: BatchExpiryResult = inp.batch_result
    rec_id = inp.recommendation_id or b.recommendation.recommendation_id
    registry = FactRegistry()

    conflicts: list[str] = []
    missing: list[str] = []
    warnings: list[str] = list(b.data_quality_warnings)
    refs: list[SourceReference] = [
        SourceReference(
            source_module=SourceModule.MODULE_02_EXPIRY,
            entity_type="BatchExpiryResult",
            record_id=rec_id,
            facility_id=b.facility_id,
            medicine_id=b.medicine_id,
            batch_id=b.batch_id,
            as_of_date=b.as_of_date,
            confidence_status=b.confidence_status,
        )
    ]
    modules: list[SourceModule] = [SourceModule.MODULE_02_EXPIRY]
    conf_map: dict[str, ConfidenceStatus] = {
        SourceModule.MODULE_02_EXPIRY.value: b.confidence_status
    }

    for metric_name, label, value, unit, path, rule, epistemic in (
        (
            "original_quantity",
            "Batch original quantity",
            b.original_quantity,
            b.unit,
            "BatchExpiryResult.original_quantity",
            "Observed batch quantity in inventory snapshot",
            EpistemicCategory.OBSERVED,
        ),
        (
            "expiry_date",
            "Batch expiry date",
            b.expiry_date,
            "none",
            "BatchExpiryResult.expiry_date",
            "Recorded manufacturer expiry date for batch",
            EpistemicCategory.OBSERVED,
        ),
        (
            "days_until_expiry",
            "Remaining shelf life at snapshot",
            b.days_until_expiry,
            "days",
            "BatchExpiryResult.days_until_expiry",
            "expiry_date - as_of_date",
            EpistemicCategory.CALCULATED,
        ),
        (
            "projected_consumed",
            "Projected batch consumption under FEFO",
            b.projected_consumed,
            b.unit,
            "BatchExpiryResult.projected_consumed",
            "First Expiry, First Out allocation against daily demand trajectory",
            EpistemicCategory.PROJECTED,
        ),
        (
            "projected_wastage",
            "Projected wastage at expiry",
            b.projected_wastage,
            b.unit,
            "BatchExpiryResult.projected_wastage",
            "Unconsumed quantity remaining on expiry_date after daily consumption",
            EpistemicCategory.PROJECTED,
        ),
        (
            "closing_usable_quantity",
            "Projected usable balance at horizon end",
            b.closing_usable_quantity,
            b.unit,
            "BatchExpiryResult.closing_usable_quantity",
            "Remaining non-expired batch units at simulation end date",
            EpistemicCategory.PROJECTED,
        ),
        (
            "expiry_risk",
            "Batch expiry risk tier",
            b.expiry_risk.value,
            "none",
            "BatchExpiryResult.expiry_risk",
            "Expiry risk classification by wastage & remaining shelf life",
            EpistemicCategory.CALCULATED,
        ),
        (
            "recommendation_type",
            "Expiry recommendation type",
            b.recommendation.recommendation_type.value,
            "none",
            "BatchExpiryResult.recommendation.recommendation_type",
            "Rule-based advisory inventory action classification",
            EpistemicCategory.PROPOSED,
        ),
    ):
        _reg(
            registry,
            source_module=SourceModule.MODULE_02_EXPIRY,
            entity_type="BatchExpiryResult",
            record_id=rec_id,
            facility_id=b.facility_id,
            medicine_id=b.medicine_id,
            batch_id=b.batch_id,
            metric_name=metric_name,
            display_label=label,
            value=value,
            unit=unit,
            source_path=path,
            formula_or_rule=rule,
            epistemic_category=epistemic,
            as_of_date=b.as_of_date,
            confidence_status=b.confidence_status,
        )

    if (
        b.expiry_risk == ExpiryRiskTier.UNKNOWN
        or b.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
    ):
        missing.append(
            f"Expiry confidence is {b.confidence_status.value} and expiry_risk is "
            f"{b.expiry_risk.value}."
        )

    if inp.expiry_summary is not None:
        es = inp.expiry_summary
        if es.as_of_date != b.as_of_date:
            conflicts.append(
                f"ExpirySummary as_of_date {es.as_of_date.isoformat()} differs from "
                f"BatchExpiryResult as_of_date {b.as_of_date.isoformat()}."
            )
        if es.facility_id != b.facility_id or es.medicine_id != b.medicine_id:
            conflicts.append(
                f"ExpirySummary ({es.facility_id}, {es.medicine_id}) mismatches "
                f"BatchExpiryResult ({b.facility_id}, {b.medicine_id})."
            )
        matching_in_summary = [item for item in es.batch_results if item.batch_id == b.batch_id]
        if not matching_in_summary:
            conflicts.append(
                f"Batch {b.batch_id} does not appear in "
                "FacilityMedicineExpirySummary.batch_results."
            )
        elif matching_in_summary[0].original_quantity != b.original_quantity:
            conflicts.append(
                f"Batch {b.batch_id} quantity ({b.original_quantity}) conflicts with summary "
                f"({matching_in_summary[0].original_quantity})."
            )
        warnings.extend(es.data_quality_warnings)

    if inp.forecast is not None:
        fc = inp.forecast
        modules.append(SourceModule.MODULE_01_FORECASTING)
        conf_map[SourceModule.MODULE_01_FORECASTING.value] = fc.confidence_status
        fc_rec_id = f"FC-{fc.facility_id}-{fc.medicine_id}"
        refs.append(
            SourceReference(
                source_module=SourceModule.MODULE_01_FORECASTING,
                entity_type="ForecastResponse",
                record_id=fc_rec_id,
                facility_id=fc.facility_id,
                medicine_id=fc.medicine_id,
                as_of_date=fc.as_of_date,
                confidence_status=fc.confidence_status,
            )
        )
        if fc.as_of_date != b.as_of_date:
            conflicts.append(
                f"Forecast as_of_date {fc.as_of_date.isoformat()} differs from batch as_of_date "
                f"{b.as_of_date.isoformat()}."
            )
        if fc.facility_id != b.facility_id or fc.medicine_id != b.medicine_id:
            conflicts.append(
                f"Forecast ({fc.facility_id}, {fc.medicine_id}) mismatches batch "
                f"({b.facility_id}, {b.medicine_id})."
            )
        if (
            inp.expiry_summary is not None
            and fc.usable_stock != inp.expiry_summary.opening_usable_inventory
        ):
            conflicts.append(
                f"Forecast usable_stock ({fc.usable_stock}) conflicts with ExpirySummary "
                f"opening_usable_inventory ({inp.expiry_summary.opening_usable_inventory})."
            )
        _register_forecast_facts(registry, fc, rec_id=fc_rec_id)
        warnings.extend(fc.data_quality_warnings)

    assumptions = tuple(
        dict.fromkeys(
            (
                "FEFO issues earliest-expiring usable inventory first on each simulated day.",
                *b.recommendation.assumptions,
            )
        )
    )
    facts = registry.facts
    exp_id = _build_explanation_id(
        explanation_type=ExplanationType.EXPIRY,
        recommendation_id=rec_id,
        snapshot_date=b.as_of_date,
        fact_ids=tuple(f.fact_id for f in facts),
    )
    bundle = EvidenceBundle(
        explanation_id=exp_id,
        recommendation_id=rec_id,
        explanation_type=ExplanationType.EXPIRY,
        source_modules=tuple(dict.fromkeys(modules)),
        source_record_references=tuple(refs),
        facts=facts,
        assumptions=assumptions,
        data_quality_warnings=tuple(dict.fromkeys(warnings)),
        confidence_statuses=conf_map,
        conflicting_checks=tuple(conflicts),
        missing_evidence_items=tuple(missing),
        snapshot_date=b.as_of_date,
    )
    return ExtractedEvidence(
        bundle=bundle,
        registry=registry,
        primary_facility_id=b.facility_id,
        primary_medicine_id=b.medicine_id,
        primary_batch_id=b.batch_id,
    )


def extract_redistribution_evidence(inp: RedistributionExplanationInput) -> ExtractedEvidence:
    """Normalize Module 03 ``TransferProposal`` and rejected candidate evidence."""
    p = inp.proposal
    rec_id = p.proposal_id
    registry = FactRegistry()
    conflicts: list[str] = []
    missing: list[str] = []
    warnings: list[str] = []
    modules: list[SourceModule] = [SourceModule.MODULE_03_REDISTRIBUTION]
    conf_map: dict[str, ConfidenceStatus] = {
        SourceModule.MODULE_03_REDISTRIBUTION.value: p.confidence_status
    }
    refs: list[SourceReference] = [
        SourceReference(
            source_module=SourceModule.MODULE_03_REDISTRIBUTION,
            entity_type="TransferProposal",
            record_id=p.proposal_id,
            facility_id=p.to_facility_id,
            medicine_id=p.medicine_id,
            batch_id=p.batch_id,
            as_of_date=p.as_of_date,
            confidence_status=p.confidence_status,
        )
    ]

    for metric_name, label, value, unit, path, rule, epistemic, fac_id in (
        (
            "proposed_quantity",
            "Proposed transfer quantity",
            p.quantity,
            "units",
            "TransferProposal.quantity",
            "Greedy allocation bounded by surplus, link max_units, and receiver absorption",
            EpistemicCategory.PROPOSED,
            p.to_facility_id,
        ),
        (
            "transit_days",
            "Transport transit time",
            p.transit_days,
            "days",
            "TransferProposal.transit_days",
            "Configured directed link transit duration",
            EpistemicCategory.OBSERVED,
            p.to_facility_id,
        ),
        (
            "expected_arrival_date",
            "Projected transfer arrival date",
            p.expected_arrival_date,
            "none",
            "TransferProposal.expected_arrival_date",
            "departure_date + transit_days",
            EpistemicCategory.PROJECTED,
            p.to_facility_id,
        ),
        (
            "donor_projected_stock_before_transfer",
            "Donor projected usable stock before transfer",
            p.donor_projected_stock_before_transfer,
            "units",
            "TransferProposal.donor_projected_stock_before_transfer",
            "Donor FEFO usable inventory at snapshot",
            EpistemicCategory.PROJECTED,
            p.from_facility_id,
        ),
        (
            "donor_protected_reserve",
            "Donor protected safety reserve",
            p.donor_protected_reserve,
            "units",
            "TransferProposal.donor_protected_reserve",
            "donor_protection_demand + donor_safety_stock",
            EpistemicCategory.CALCULATED,
            p.from_facility_id,
        ),
        (
            "donor_remaining_surplus",
            "Donor remaining surplus after proposal",
            p.donor_remaining_surplus,
            "units",
            "TransferProposal.donor_remaining_surplus",
            "donor_surplus_before_transfer - proposed_quantity",
            EpistemicCategory.CALCULATED,
            p.from_facility_id,
        ),
        (
            "receiver_projected_stock_at_arrival",
            "Receiver projected stock at arrival",
            p.receiver_projected_stock_at_arrival,
            "units",
            "TransferProposal.receiver_projected_stock_at_arrival",
            "Receiver FEFO stock projected before transfer arrives",
            EpistemicCategory.PROJECTED,
            p.to_facility_id,
        ),
        (
            "receiver_need",
            "Receiver calculated shortage need",
            p.receiver_need,
            "units",
            "TransferProposal.receiver_need",
            "Target cover demand - receiver_projected_stock_at_arrival",
            EpistemicCategory.CALCULATED,
            p.to_facility_id,
        ),
        (
            "donor_batch_expiry_date",
            "Donor batch expiry date",
            p.donor_batch_expiry_date,
            "none",
            "TransferProposal.donor_batch_expiry_date",
            "Batch expiry date from donor inventory snapshot",
            EpistemicCategory.OBSERVED,
            p.from_facility_id,
        ),
        (
            "remaining_shelf_life_on_arrival",
            "Remaining shelf life on arrival",
            p.remaining_shelf_life_on_arrival,
            "days",
            "TransferProposal.remaining_shelf_life_on_arrival",
            "donor_batch_expiry_date - expected_arrival_date",
            EpistemicCategory.CALCULATED,
            p.to_facility_id,
        ),
        (
            "projected_wastage_avoided",
            "Projected expiry wastage avoided",
            p.projected_wastage_avoided,
            "units",
            "TransferProposal.projected_wastage_avoided",
            "Donor expiry risk quantity absorbed at receiver before expiry",
            EpistemicCategory.PROJECTED,
            p.from_facility_id,
        ),
        (
            "proposal_status",
            "Proposal approval status",
            p.status.value,
            "none",
            "TransferProposal.status",
            "Advisory proposal awaiting human review",
            EpistemicCategory.PROPOSED,
            p.to_facility_id,
        ),
        (
            "receiver_risk_before_transfer",
            "Receiver stockout risk before transfer",
            p.receiver_risk_before_transfer.value,
            "none",
            "TransferProposal.receiver_risk_before_transfer",
            "Module 01 stockout risk tier",
            EpistemicCategory.CALCULATED,
            p.to_facility_id,
        ),
        (
            "receiver_risk_after_proposed_transfer",
            "Receiver projected risk if transfer approved",
            p.receiver_risk_after_proposed_transfer.value,
            "none",
            "TransferProposal.receiver_risk_after_proposed_transfer",
            "Risk tier re-evaluated including proposed transfer quantity",
            EpistemicCategory.PROJECTED,
            p.to_facility_id,
        ),
        (
            "donor_risk_after_proposed_transfer",
            "Donor projected risk if transfer approved",
            p.donor_risk_after_proposed_transfer.value,
            "none",
            "TransferProposal.donor_risk_after_proposed_transfer",
            "Risk tier after subtracting proposed transfer from donor",
            EpistemicCategory.PROJECTED,
            p.from_facility_id,
        ),
    ):
        _reg(
            registry,
            source_module=SourceModule.MODULE_03_REDISTRIBUTION,
            entity_type="TransferProposal",
            record_id=p.proposal_id,
            facility_id=fac_id,
            medicine_id=p.medicine_id,
            batch_id=p.batch_id,
            metric_name=metric_name,
            display_label=label,
            value=value,
            unit=unit,
            source_path=path,
            formula_or_rule=rule,
            epistemic_category=epistemic,
            as_of_date=p.as_of_date,
            confidence_status=p.confidence_status,
        )

    for label_role, fc_opt, expected_fac in (
        ("donor_forecast", inp.donor_forecast, p.from_facility_id),
        ("receiver_forecast", inp.receiver_forecast, p.to_facility_id),
    ):
        if fc_opt is not None:
            modules.append(SourceModule.MODULE_01_FORECASTING)
            conf_map[f"{SourceModule.MODULE_01_FORECASTING.value}:{label_role}"] = (
                fc_opt.confidence_status
            )
            fc_rec_id = f"FC-{fc_opt.facility_id}-{fc_opt.medicine_id}"
            refs.append(
                SourceReference(
                    source_module=SourceModule.MODULE_01_FORECASTING,
                    entity_type="ForecastResponse",
                    record_id=fc_rec_id,
                    facility_id=fc_opt.facility_id,
                    medicine_id=fc_opt.medicine_id,
                    as_of_date=fc_opt.as_of_date,
                    confidence_status=fc_opt.confidence_status,
                )
            )
            if fc_opt.as_of_date != p.as_of_date:
                conflicts.append(
                    f"{label_role} as_of_date {fc_opt.as_of_date.isoformat()} differs from "
                    f"proposal as_of_date {p.as_of_date.isoformat()}."
                )
            if fc_opt.facility_id != expected_fac or fc_opt.medicine_id != p.medicine_id:
                conflicts.append(
                    f"{label_role} ({fc_opt.facility_id}, {fc_opt.medicine_id}) mismatches "
                    f"expected ({expected_fac}, {p.medicine_id})."
                )
            _register_forecast_facts(registry, fc_opt, rec_id=fc_rec_id)
            warnings.extend(fc_opt.data_quality_warnings)

    if p.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA:
        missing.append("Proposal confidence is INSUFFICIENT_DATA.")

    assumptions = (
        "Proposal uses Module 03 greedy matching (advisory heuristic, not globally optimal).",
        f"Transfer benefits remain conditional until human coordinator approves {p.proposal_id}.",
    )
    facts = registry.facts
    exp_id = _build_explanation_id(
        explanation_type=ExplanationType.REDISTRIBUTION,
        recommendation_id=rec_id,
        snapshot_date=p.as_of_date,
        fact_ids=tuple(f.fact_id for f in facts),
    )
    bundle = EvidenceBundle(
        explanation_id=exp_id,
        recommendation_id=rec_id,
        explanation_type=ExplanationType.REDISTRIBUTION,
        source_modules=tuple(dict.fromkeys(modules)),
        source_record_references=tuple(refs),
        facts=facts,
        assumptions=assumptions,
        data_quality_warnings=tuple(dict.fromkeys(warnings)),
        confidence_statuses=conf_map,
        conflicting_checks=tuple(conflicts),
        missing_evidence_items=tuple(missing),
        snapshot_date=p.as_of_date,
    )
    return ExtractedEvidence(
        bundle=bundle,
        registry=registry,
        primary_facility_id=p.to_facility_id,
        primary_medicine_id=p.medicine_id,
        primary_batch_id=p.batch_id,
    )


def extract_procurement_evidence(inp: ProcurementExplanationInput) -> ExtractedEvidence:
    """Normalize Module 04 ``ProcurementSuggestion`` and coupled upstream context."""
    s = inp.suggestion
    rec_id = s.suggestion_id
    registry = FactRegistry()
    conflicts: list[str] = []
    missing: list[str] = []
    warnings: list[str] = list(s.reasoning_trace.data_quality_warnings)
    modules: list[SourceModule] = [SourceModule.MODULE_04_PROCUREMENT]
    conf_map: dict[str, ConfidenceStatus] = {
        SourceModule.MODULE_04_PROCUREMENT.value: s.confidence_status
    }
    refs: list[SourceReference] = [
        SourceReference(
            source_module=SourceModule.MODULE_04_PROCUREMENT,
            entity_type="ProcurementSuggestion",
            record_id=s.suggestion_id,
            facility_id=s.facility_id,
            medicine_id=s.medicine_id,
            as_of_date=s.as_of_date,
            confidence_status=s.confidence_status,
        )
    ]

    for metric_name, label, value, unit, path, rule, epistemic in (
        (
            "usable_stock",
            "Authoritative usable batch stock",
            s.usable_stock,
            "units",
            "ProcurementSuggestion.usable_stock",
            "Sum of non-expired facility batches at as_of_date",
            EpistemicCategory.OBSERVED,
        ),
        (
            "inventory_position",
            "Committed inventory position",
            s.inventory_position,
            "units",
            "ProcurementSuggestion.inventory_position",
            "usable_stock + confirmed_supplier_inbound + approved_transfer_inbound - reserved",
            EpistemicCategory.CALCULATED,
        ),
        (
            "lead_time_days",
            "Primary supplier lead time",
            s.lead_time_days,
            "days",
            "ProcurementSuggestion.lead_time_days",
            "Selected primary supplier lead time",
            EpistemicCategory.OBSERVED,
        ),
        (
            "expected_arrival_date",
            "Expected supplier arrival date",
            s.expected_arrival_date,
            "none",
            "ProcurementSuggestion.expected_arrival_date",
            "as_of_date + lead_time_days",
            EpistemicCategory.PROJECTED,
        ),
        (
            "lead_time_demand",
            "Projected demand during lead time",
            s.lead_time_demand,
            "units",
            "ProcurementSuggestion.lead_time_demand",
            "Sum of Module 01 daily forecasts over [as_of_date, as_of_date + L - 1]",
            EpistemicCategory.PROJECTED,
        ),
        (
            "safety_stock",
            "Historical-variability safety stock",
            s.safety_stock,
            "units",
            "ProcurementSuggestion.safety_stock",
            "ceil(z * historical_daily_demand_std(ddof=1) * sqrt(L)) via Module 03",
            EpistemicCategory.CALCULATED,
        ),
        (
            "reorder_point",
            "Calculated reorder point",
            s.reorder_point,
            "units",
            "ProcurementSuggestion.reorder_point",
            "lead_time_demand + safety_stock",
            EpistemicCategory.CALCULATED,
        ),
        (
            "target_cover_demand",
            "Projected target-cover demand after arrival",
            s.target_cover_demand,
            "units",
            "ProcurementSuggestion.target_cover_demand",
            "Sum of Module 01 daily forecasts over [D + L, D + L + C - 1]",
            EpistemicCategory.PROJECTED,
        ),
        (
            "projected_stock_at_receipt",
            "FEFO projected stock at supplier receipt",
            s.projected_stock_at_receipt,
            "units",
            "ProcurementSuggestion.projected_stock_at_receipt",
            "Module 02 FEFO survival simulation across lead time with committed inbound",
            EpistemicCategory.PROJECTED,
        ),
        (
            "raw_order_quantity",
            "Unconstrained raw order need",
            s.raw_order_quantity,
            "units",
            "ProcurementSuggestion.raw_order_quantity",
            "max(0, target_cover_demand + safety_stock - projected_stock_at_receipt)",
            EpistemicCategory.CALCULATED,
        ),
        (
            "final_order_quantity",
            "Recommended committed order quantity",
            s.final_order_quantity,
            "units",
            "ProcurementSuggestion.final_order_quantity",
            "Scenario B (Committed) rounded to order_multiple, MOQ, and max cap",
            EpistemicCategory.PROPOSED,
        ),
        (
            "baseline_order_quantity",
            "Scenario A baseline order quantity",
            s.scenarios.baseline_order_quantity,
            "units",
            "ProcurementSuggestion.scenarios.baseline_order_quantity",
            "Replenishment need ignoring all inter-facility transfers",
            EpistemicCategory.CALCULATED,
        ),
        (
            "committed_order_quantity",
            "Scenario B committed order quantity",
            s.scenarios.committed_order_quantity,
            "units",
            "ProcurementSuggestion.scenarios.committed_order_quantity",
            "Replenishment need crediting confirmed supplier PO and approved transfers",
            EpistemicCategory.PROPOSED,
        ),
        (
            "conditional_order_quantity",
            "Scenario C conditional order quantity",
            s.scenarios.conditional_order_quantity,
            "units",
            "ProcurementSuggestion.scenarios.conditional_order_quantity",
            "Hypothetical need if pending Module 03 PROPOSED transfers are approved",
            EpistemicCategory.PROJECTED,
        ),
        (
            "confirmed_supplier_inbound",
            "Confirmed supplier inbound before arrival",
            s.scenarios.confirmed_supplier_inbound,
            "units",
            "ProcurementSuggestion.scenarios.confirmed_supplier_inbound",
            "Sum of CONFIRMED/IN_TRANSIT SUPPLIER_PO arriving <= expected_arrival_date",
            EpistemicCategory.CONFIRMED,
        ),
        (
            "approved_transfer_inbound",
            "Approved transfer inbound before arrival",
            s.scenarios.approved_transfer_inbound,
            "units",
            "ProcurementSuggestion.scenarios.approved_transfer_inbound",
            "Sum of APPROVED/IN_TRANSIT transfers arriving <= expected_arrival_date",
            EpistemicCategory.CONFIRMED,
        ),
        (
            "pending_proposed_transfer_inbound",
            "Pending proposed transfer inbound",
            s.scenarios.pending_proposed_transfer_inbound,
            "units",
            "ProcurementSuggestion.scenarios.pending_proposed_transfer_inbound",
            "Sum of unapproved Module 03 PROPOSED transfers arriving <= arrival_date",
            EpistemicCategory.PROPOSED,
        ),
        (
            "uncovered_quantity",
            "Uncovered need above supplier max cap",
            s.uncovered_quantity,
            "units",
            "ProcurementSuggestion.uncovered_quantity",
            "max(0, raw_order_quantity - final_order_quantity)",
            EpistemicCategory.CALCULATED,
        ),
        (
            "uncovered_demand_before_arrival",
            "Projected uncovered demand before arrival",
            s.uncovered_demand_before_arrival,
            "units",
            "ProcurementSuggestion.uncovered_demand_before_arrival",
            "Cumulative pre-arrival demand unfilled under FEFO before arrival",
            EpistemicCategory.PROJECTED,
        ),
        (
            "procurement_action",
            "Recommended procurement action",
            s.procurement_action.value,
            "none",
            "ProcurementSuggestion.procurement_action",
            "Precedence-based advisory classification",
            EpistemicCategory.PROPOSED,
        ),
        (
            "post_arrival_expiry_risk",
            "Post-arrival expiry risk",
            s.post_arrival_expiry_risk.value,
            "none",
            "ProcurementSuggestion.post_arrival_expiry_risk",
            "FEFO post-receipt expiry assessment for proposed order lot",
            EpistemicCategory.PROJECTED,
        ),
    ):
        _reg(
            registry,
            source_module=SourceModule.MODULE_04_PROCUREMENT,
            entity_type="ProcurementSuggestion",
            record_id=s.suggestion_id,
            facility_id=s.facility_id,
            medicine_id=s.medicine_id,
            metric_name=metric_name,
            display_label=label,
            value=value,
            unit=unit,
            source_path=path,
            formula_or_rule=rule,
            epistemic_category=epistemic,
            as_of_date=s.as_of_date,
            confidence_status=s.confidence_status,
        )

    if s.supplier_id is None or s.safety_stock is None or s.final_order_quantity is None:
        missing.append(
            "Incomplete procurement planning parameters (missing supplier, horizon, or "
            "historical safety stock)."
        )

    if inp.forecast is not None:
        fc = inp.forecast
        modules.append(SourceModule.MODULE_01_FORECASTING)
        conf_map[SourceModule.MODULE_01_FORECASTING.value] = fc.confidence_status
        fc_rec_id = f"FC-{fc.facility_id}-{fc.medicine_id}"
        refs.append(
            SourceReference(
                source_module=SourceModule.MODULE_01_FORECASTING,
                entity_type="ForecastResponse",
                record_id=fc_rec_id,
                facility_id=fc.facility_id,
                medicine_id=fc.medicine_id,
                as_of_date=fc.as_of_date,
                confidence_status=fc.confidence_status,
            )
        )
        if fc.as_of_date != s.as_of_date:
            conflicts.append(
                f"Forecast as_of_date {fc.as_of_date.isoformat()} differs from suggestion "
                f"as_of_date {s.as_of_date.isoformat()}."
            )
        if fc.facility_id != s.facility_id or fc.medicine_id != s.medicine_id:
            conflicts.append(
                f"Forecast ({fc.facility_id}, {fc.medicine_id}) mismatches suggestion "
                f"({s.facility_id}, {s.medicine_id})."
            )
        if fc.usable_stock != s.usable_stock:
            conflicts.append(
                f"Forecast usable_stock ({fc.usable_stock}) differs from authoritative batch "
                f"usable_stock ({s.usable_stock})."
            )
        _register_forecast_facts(registry, fc, rec_id=fc_rec_id)

    for prop in inp.transfer_proposals:
        modules.append(SourceModule.MODULE_03_REDISTRIBUTION)
        conf_map[f"{SourceModule.MODULE_03_REDISTRIBUTION.value}:{prop.proposal_id}"] = (
            prop.confidence_status
        )
        refs.append(
            SourceReference(
                source_module=SourceModule.MODULE_03_REDISTRIBUTION,
                entity_type="TransferProposal",
                record_id=prop.proposal_id,
                facility_id=prop.to_facility_id,
                medicine_id=prop.medicine_id,
                batch_id=prop.batch_id,
                as_of_date=prop.as_of_date,
                confidence_status=prop.confidence_status,
            )
        )
        if prop.as_of_date != s.as_of_date:
            conflicts.append(
                f"TransferProposal {prop.proposal_id} as_of_date {prop.as_of_date.isoformat()} "
                f"differs from procurement date {s.as_of_date.isoformat()}."
            )
        if prop.to_facility_id != s.facility_id or prop.medicine_id != s.medicine_id:
            conflicts.append(
                f"TransferProposal {prop.proposal_id} target "
                f"({prop.to_facility_id}, {prop.medicine_id}) mismatches suggestion "
                f"({s.facility_id}, {s.medicine_id})."
            )

    assumptions = (
        "Scenario B (Committed) never reduces orders for unapproved Module 03 PROPOSED transfers.",
        "Pending transfers reduce procurement only in Scenario C (Conditional) once approved.",
    )
    facts = registry.facts
    exp_id = _build_explanation_id(
        explanation_type=ExplanationType.PROCUREMENT,
        recommendation_id=rec_id,
        snapshot_date=s.as_of_date,
        fact_ids=tuple(f.fact_id for f in facts),
    )
    bundle = EvidenceBundle(
        explanation_id=exp_id,
        recommendation_id=rec_id,
        explanation_type=ExplanationType.PROCUREMENT,
        source_modules=tuple(dict.fromkeys(modules)),
        source_record_references=tuple(refs),
        facts=facts,
        assumptions=assumptions,
        data_quality_warnings=tuple(dict.fromkeys(warnings)),
        confidence_statuses=conf_map,
        conflicting_checks=tuple(conflicts),
        missing_evidence_items=tuple(missing),
        snapshot_date=s.as_of_date,
    )
    return ExtractedEvidence(
        bundle=bundle,
        registry=registry,
        primary_facility_id=s.facility_id,
        primary_medicine_id=s.medicine_id,
        primary_batch_id=None,
    )


def extract_network_evidence(inp: NetworkExplanationInput) -> ExtractedEvidence:
    """Normalize network-level Module 03 and Module 04 summaries (plus optional 01/02 slices)."""
    snap = inp.snapshot_date
    rec_id = inp.recommendation_id or f"NET-{snap.isoformat()}"
    registry = FactRegistry()
    conflicts: list[str] = []
    missing: list[str] = []
    warnings: list[str] = []
    modules: list[SourceModule] = []
    refs: list[SourceReference] = []
    conf_map: dict[str, ConfidenceStatus] = {}

    if inp.redistribution_summary is None and inp.procurement_summary is None:
        missing.append(
            "Both RedistributionSummary and ProcurementNetworkSummary are missing for "
            "network synthesis."
        )

    if inp.redistribution_summary is not None:
        rs = inp.redistribution_summary
        red_rec_id = f"RED-{rs.planning_as_of_date.isoformat()}"
        modules.append(SourceModule.MODULE_03_REDISTRIBUTION)
        refs.append(
            SourceReference(
                source_module=SourceModule.MODULE_03_REDISTRIBUTION,
                entity_type="RedistributionSummary",
                record_id=red_rec_id,
                facility_id="NETWORK",
                medicine_id="ALL",
                as_of_date=rs.planning_as_of_date,
                confidence_status=ConfidenceStatus.MEDIUM,
            )
        )
        if rs.planning_as_of_date != snap:
            conflicts.append(
                f"RedistributionSummary date {rs.planning_as_of_date.isoformat()} differs from "
                f"network snapshot {snap.isoformat()}."
            )
        for metric, label, val, unit, path, epistemic in (
            (
                "red_facilities",
                "Facilities analysed (redistribution)",
                rs.facilities_analysed,
                "none",
                "RedistributionSummary.facilities_analysed",
                EpistemicCategory.OBSERVED,
            ),
            (
                "receivers_identified",
                "At-risk receiver pairs",
                rs.receivers_identified,
                "none",
                "RedistributionSummary.receivers_identified",
                EpistemicCategory.CALCULATED,
            ),
            (
                "proposals_generated",
                "Redistribution proposals generated",
                rs.proposals_generated,
                "none",
                "RedistributionSummary.proposals_generated",
                EpistemicCategory.PROPOSED,
            ),
            (
                "proposed_transfer_units",
                "Proposed transfer units",
                rs.proposed_transfer_units,
                "units",
                "RedistributionSummary.proposed_transfer_units",
                EpistemicCategory.PROPOSED,
            ),
            (
                "projected_wastage_avoided",
                "Projected expiry wastage avoided via transfers",
                rs.projected_wastage_avoided,
                "units",
                "RedistributionSummary.projected_wastage_avoided",
                EpistemicCategory.PROJECTED,
            ),
            (
                "red_unresolved_shortage_units",
                "Unresolved shortage units after transfers",
                rs.unresolved_shortage_units,
                "units",
                "RedistributionSummary.unresolved_shortage_units",
                EpistemicCategory.PROJECTED,
            ),
        ):
            _reg(
                registry,
                source_module=SourceModule.MODULE_03_REDISTRIBUTION,
                entity_type="RedistributionSummary",
                record_id=red_rec_id,
                facility_id="NETWORK",
                medicine_id="ALL",
                metric_name=metric,
                display_label=label,
                value=val,
                unit=unit,
                source_path=path,
                formula_or_rule="Network aggregation of Module 03 greedy proposals",
                epistemic_category=epistemic,
                as_of_date=rs.planning_as_of_date,
                confidence_status=ConfidenceStatus.HIGH,
            )

    if inp.procurement_summary is not None:
        ps = inp.procurement_summary
        proc_rec_id = f"PROC-NET-{ps.planning_as_of_date.isoformat()}"
        modules.append(SourceModule.MODULE_04_PROCUREMENT)
        refs.append(
            SourceReference(
                source_module=SourceModule.MODULE_04_PROCUREMENT,
                entity_type="ProcurementNetworkSummary",
                record_id=proc_rec_id,
                facility_id="NETWORK",
                medicine_id="ALL",
                as_of_date=ps.planning_as_of_date,
                confidence_status=ConfidenceStatus.MEDIUM,
            )
        )
        if ps.planning_as_of_date != snap:
            conflicts.append(
                f"ProcurementNetworkSummary date {ps.planning_as_of_date.isoformat()} differs "
                f"from network snapshot {snap.isoformat()}."
            )
        for metric, label, val, unit, path, epistemic in (
            (
                "proc_facilities",
                "Facilities analysed (procurement)",
                ps.facilities_analysed,
                "none",
                "ProcurementNetworkSummary.facilities_analysed",
                EpistemicCategory.OBSERVED,
            ),
            (
                "reorder_alert_count",
                "Active procurement alerts",
                ps.reorder_alert_count,
                "none",
                "ProcurementNetworkSummary.reorder_alert_count",
                EpistemicCategory.PROPOSED,
            ),
            (
                "emergency_review_count",
                "Emergency pre-arrival shortage reviews",
                ps.emergency_review_count,
                "none",
                "ProcurementNetworkSummary.emergency_review_count",
                EpistemicCategory.CALCULATED,
            ),
            (
                "total_committed_order_units",
                "Total committed procurement units",
                ps.total_committed_order_units,
                "units",
                "ProcurementNetworkSummary.total_committed_order_units",
                EpistemicCategory.PROPOSED,
            ),
            (
                "total_conditional_order_units",
                "Total conditional procurement units",
                ps.total_conditional_order_units,
                "units",
                "ProcurementNetworkSummary.total_conditional_order_units",
                EpistemicCategory.PROJECTED,
            ),
            (
                "proc_unresolved_shortage_count",
                "Unresolved procurement shortages",
                ps.unresolved_shortage_count,
                "none",
                "ProcurementNetworkSummary.unresolved_shortage_count",
                EpistemicCategory.PROJECTED,
            ),
            (
                "data_review_required_count",
                "Snapshots requiring data review",
                ps.data_review_required_count,
                "none",
                "ProcurementNetworkSummary.data_review_required_count",
                EpistemicCategory.CALCULATED,
            ),
        ):
            _reg(
                registry,
                source_module=SourceModule.MODULE_04_PROCUREMENT,
                entity_type="ProcurementNetworkSummary",
                record_id=proc_rec_id,
                facility_id="NETWORK",
                medicine_id="ALL",
                metric_name=metric,
                display_label=label,
                value=val,
                unit=unit,
                source_path=path,
                formula_or_rule="Network aggregation of Module 04 Scenario B & C outputs",
                epistemic_category=epistemic,
                as_of_date=ps.planning_as_of_date,
                confidence_status=ConfidenceStatus.HIGH,
            )

    total_projected_wastage = 0.0
    for fc in inp.forecasts:
        modules.append(SourceModule.MODULE_01_FORECASTING)
        conf_key = f"{SourceModule.MODULE_01_FORECASTING.value}:{fc.facility_id}:{fc.medicine_id}"
        conf_map[conf_key] = fc.confidence_status
        if fc.as_of_date != snap:
            conflicts.append(
                f"Forecast ({fc.facility_id}, {fc.medicine_id}) date {fc.as_of_date.isoformat()} "
                f"differs from network snapshot {snap.isoformat()}."
            )
        warnings.extend(fc.data_quality_warnings)

    for es in inp.expiry_summaries:
        modules.append(SourceModule.MODULE_02_EXPIRY)
        conf_key = f"{SourceModule.MODULE_02_EXPIRY.value}:{es.facility_id}:{es.medicine_id}"
        conf_map[conf_key] = es.confidence_status
        if es.as_of_date != snap:
            conflicts.append(
                f"ExpirySummary ({es.facility_id}, {es.medicine_id}) date "
                f"{es.as_of_date.isoformat()} differs from network snapshot {snap.isoformat()}."
            )
        if es.total_projected_wastage is not None:
            total_projected_wastage += es.total_projected_wastage
        warnings.extend(es.data_quality_warnings)

    if inp.expiry_summaries:
        _reg(
            registry,
            source_module=SourceModule.MODULE_02_EXPIRY,
            entity_type="ExpirySummaryCollection",
            record_id=rec_id,
            facility_id="NETWORK",
            medicine_id="ALL",
            metric_name="network_projected_expiry_wastage",
            display_label="Total projected network expiry wastage",
            value=round(total_projected_wastage, 2),
            unit="units",
            source_path="ExpirySummary[].total_projected_wastage",
            formula_or_rule="Sum of FEFO projected wastage across supplied expiry summaries",
            epistemic_category=EpistemicCategory.PROJECTED,
            as_of_date=snap,
            confidence_status=ConfidenceStatus.MEDIUM,
        )

    assumptions = (
        "Network metrics summarize supplied module snapshots; confidence is tracked per source.",
    )
    facts = registry.facts
    exp_id = _build_explanation_id(
        explanation_type=ExplanationType.NETWORK,
        recommendation_id=rec_id,
        snapshot_date=snap,
        fact_ids=tuple(f.fact_id for f in facts),
    )
    bundle = EvidenceBundle(
        explanation_id=exp_id,
        recommendation_id=rec_id,
        explanation_type=ExplanationType.NETWORK,
        source_modules=tuple(dict.fromkeys(modules)),
        source_record_references=tuple(refs),
        facts=facts,
        assumptions=assumptions,
        data_quality_warnings=tuple(dict.fromkeys(warnings)),
        confidence_statuses=conf_map,
        conflicting_checks=tuple(conflicts),
        missing_evidence_items=tuple(missing),
        snapshot_date=snap,
    )
    return ExtractedEvidence(
        bundle=bundle,
        registry=registry,
        primary_facility_id="NETWORK",
        primary_medicine_id="ALL",
        primary_batch_id=None,
    )
