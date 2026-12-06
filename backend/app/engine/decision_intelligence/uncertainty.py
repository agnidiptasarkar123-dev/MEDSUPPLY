from app.engine.decision_intelligence.domain import (
    EvidenceBundle,
    ExplanationType,
    SourceModule,
    UncertaintyKind,
    UncertaintyNote,
)
from app.engine.forecasting.domain import ConfidenceStatus

_CONFIDENCE_RANK: dict[ConfidenceStatus, int] = {
    ConfidenceStatus.INSUFFICIENT_DATA: 0,
    ConfidenceStatus.LOW: 1,
    ConfidenceStatus.MEDIUM: 2,
    ConfidenceStatus.HIGH: 3,
}


def conservative_confidence_status(statuses: dict[str, ConfidenceStatus]) -> ConfidenceStatus:
    """Select the most conservative existing categorical confidence without blending scores."""
    if not statuses:
        return ConfidenceStatus.INSUFFICIENT_DATA
    return min(statuses.values(), key=lambda c: _CONFIDENCE_RANK[c])


def build_uncertainty_notes(
    *,
    bundle: EvidenceBundle,
    has_pending_transfers: bool = False,
    has_missing_supplier_shelf_life: bool = False,
    has_missing_safety_stock: bool = False,
    has_partial_supply: bool = False,
) -> tuple[UncertaintyNote, ...]:
    """Produce distinct, provenance-tagged uncertainty notices without collapsing sources."""
    notes: list[UncertaintyNote] = []
    default_module = (
        bundle.source_modules[0] if bundle.source_modules else SourceModule.MODULE_03_REDISTRIBUTION
    )

    for conflict in bundle.conflicting_checks:
        notes.append(
            UncertaintyNote(
                kind=UncertaintyKind.CONFLICTING_DATA_SNAPSHOTS,
                source_module=default_module,
                confidence_status=None,
                summary=conflict,
            )
        )

    for source_key, conf in bundle.confidence_statuses.items():
        if source_key.startswith(SourceModule.MODULE_01_FORECASTING.value):
            notes.append(
                UncertaintyNote(
                    kind=(
                        UncertaintyKind.HISTORICAL_DATA_INSUFFICIENCY
                        if conf == ConfidenceStatus.INSUFFICIENT_DATA
                        else UncertaintyKind.FORECAST_UNCERTAINTY
                    ),
                    source_module=SourceModule.MODULE_01_FORECASTING,
                    confidence_status=conf,
                    summary=(
                        f"Module 01 forecast confidence is {conf.value}; projected demand and "
                        "coverage estimates depend on recorded consumption stability."
                    ),
                )
            )
        elif source_key.startswith(SourceModule.MODULE_02_EXPIRY.value):
            notes.append(
                UncertaintyNote(
                    kind=(
                        UncertaintyKind.MISSING_EXPIRY_INFORMATION
                        if conf == ConfidenceStatus.INSUFFICIENT_DATA
                        else UncertaintyKind.FORECAST_UNCERTAINTY
                    ),
                    source_module=SourceModule.MODULE_02_EXPIRY,
                    confidence_status=conf,
                    summary=(
                        f"Module 02 FEFO expiry projection confidence is {conf.value}; "
                        "projected wastage is an estimate, not physically observed wastage."
                    ),
                )
            )
        elif source_key.startswith(SourceModule.MODULE_03_REDISTRIBUTION.value):
            notes.append(
                UncertaintyNote(
                    kind=UncertaintyKind.UNCONFIRMED_TRANSPORT_DATA,
                    source_module=SourceModule.MODULE_03_REDISTRIBUTION,
                    confidence_status=conf,
                    summary=(
                        f"Module 03 redistribution transfer assessment (confidence={conf.value}) "
                        "remains proposed until authorised and dispatched."
                    ),
                )
            )
        else:
            notes.append(
                UncertaintyNote(
                    kind=UncertaintyKind.SUPPLIER_DELIVERY_UNCERTAINTY,
                    source_module=SourceModule.MODULE_04_PROCUREMENT,
                    confidence_status=conf,
                    summary=(
                        f"Module 04 procurement timing assumes catalog lead times hold "
                        f"(confidence={conf.value})."
                    ),
                )
            )

    if has_pending_transfers or bundle.explanation_type == ExplanationType.REDISTRIBUTION:
        notes.append(
            UncertaintyNote(
                kind=UncertaintyKind.PENDING_TRANSFER_APPROVALS,
                source_module=SourceModule.MODULE_03_REDISTRIBUTION,
                confidence_status=bundle.confidence_statuses.get(
                    SourceModule.MODULE_03_REDISTRIBUTION.value
                ),
                summary=(
                    "Pending PROPOSED transfers are unapproved and do not reduce committed "
                    "procurement until approved."
                ),
            )
        )

    if has_missing_safety_stock:
        notes.append(
            UncertaintyNote(
                kind=UncertaintyKind.HISTORICAL_DATA_INSUFFICIENCY,
                source_module=SourceModule.MODULE_04_PROCUREMENT,
                confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
                summary=(
                    "Historical consumption observations are insufficient to compute empirical "
                    "safety stock."
                ),
            )
        )

    if has_missing_supplier_shelf_life:
        notes.append(
            UncertaintyNote(
                kind=UncertaintyKind.MISSING_EXPIRY_INFORMATION,
                source_module=SourceModule.MODULE_04_PROCUREMENT,
                confidence_status=None,
                summary=(
                    "Supplier minimum shelf life on delivery is unspecified; post-arrival "
                    "expiry risk is UNKNOWN."
                ),
            )
        )

    if has_partial_supply:
        notes.append(
            UncertaintyNote(
                kind=UncertaintyKind.SUPPLIER_DELIVERY_UNCERTAINTY,
                source_module=SourceModule.MODULE_04_PROCUREMENT,
                confidence_status=None,
                summary=(
                    "Supplier maximum order quantity caps replenishment below full target coverage."
                ),
            )
        )

    for miss in bundle.missing_evidence_items:
        notes.append(
            UncertaintyNote(
                kind=UncertaintyKind.MISSING_INVENTORY_RECORDS,
                source_module=default_module,
                confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
                summary=miss,
            )
        )

    return tuple(notes)
