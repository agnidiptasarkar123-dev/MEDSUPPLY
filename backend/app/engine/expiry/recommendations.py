from collections.abc import Sequence

from app.engine.expiry.constants import MIN_POSITIVE_WASTAGE_THRESHOLD
from app.engine.expiry.domain import (
    BatchExpiryResult,
    BatchRecommendation,
    ExpiringBatchAlert,
    ExpiryConfig,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    RecommendationSupportingInputs,
    RecommendationType,
    SupplierReturnPolicy,
    UrgencyLevel,
)
from app.engine.expiry.risk import EXPIRY_RISK_SEVERITY_RANK
from app.engine.forecasting.domain import ConfidenceStatus


def _urgency_from_risk(risk_tier: ExpiryRiskTier) -> UrgencyLevel:
    if risk_tier in (ExpiryRiskTier.EXPIRED, ExpiryRiskTier.CRITICAL):
        return UrgencyLevel.IMMEDIATE
    if risk_tier == ExpiryRiskTier.HIGH:
        return UrgencyLevel.HIGH
    if risk_tier in (ExpiryRiskTier.MEDIUM, ExpiryRiskTier.UNKNOWN):
        return UrgencyLevel.MEDIUM
    return UrgencyLevel.LOW


def build_batch_recommendation(
    *,
    facility_id: str,
    medicine: ExpiryMedicineInfo,
    batch_id: str,
    original_quantity: int,
    days_until_expiry: int,
    projected_consumed: float | None,
    projected_wastage: float | None,
    expiry_risk: ExpiryRiskTier,
    confidence_status: ConfidenceStatus,
    config: ExpiryConfig,
    supplier_return_policy: SupplierReturnPolicy | None = None,
) -> BatchRecommendation:
    """Generate a deterministic, advisory-only recommendation for one batch.

    Never executes inventory changes, never recommends transferring or dispensing
    expired stock, and never fabricates supplier return eligibility.

    Args:
        facility_id: Owning facility identifier.
        medicine: Medicine metadata including transfer shelf-life requirement.
        batch_id: Batch identifier.
        original_quantity: Original integer batch quantity.
        days_until_expiry: Remaining shelf life in calendar days.
        projected_consumed: Simulated consumption, or ``None`` if unavailable.
        projected_wastage: Simulated expiry wastage, or ``None`` if unavailable.
        expiry_risk: Classified ``ExpiryRiskTier``.
        confidence_status: Module 01 forecast confidence status.
        config: Expiry threshold configuration.
        supplier_return_policy: Optional explicit supplier return policy.

    Returns:
        Immutable advisory ``BatchRecommendation``.
    """
    return_eligible = bool(
        supplier_return_policy is not None
        and supplier_return_policy.eligible
        and days_until_expiry >= supplier_return_policy.minimum_days_before_expiry
    )
    supporting = RecommendationSupportingInputs(
        original_quantity=original_quantity,
        projected_consumed=projected_consumed,
        projected_wastage=projected_wastage,
        days_until_expiry=days_until_expiry,
        minimum_remaining_shelf_life_for_transfer=medicine.minimum_remaining_shelf_life_for_transfer,
        supplier_return_eligible=return_eligible,
    )
    recommendation_id = f"REC-{facility_id}-{medicine.medicine_id}-{batch_id}"

    if expiry_risk == ExpiryRiskTier.EXPIRED:
        return BatchRecommendation(
            recommendation_id=recommendation_id,
            facility_id=facility_id,
            medicine_id=medicine.medicine_id,
            batch_id=batch_id,
            recommendation_type=RecommendationType.DATA_REVIEW_REQUIRED,
            affected_quantity=float(original_quantity),
            urgency=UrgencyLevel.IMMEDIATE,
            reason=(
                f"Batch expired {-days_until_expiry} day(s) ago and is excluded from usable stock; "
                "requires quarantine and physical write-off verification by authorised personnel."
            ),
            supporting_inputs=supporting,
            assumptions=("Batch expiry_date precedes snapshot as_of_date.",),
            prerequisites=(
                "Do not dispense or transfer expired inventory.",
                "Authorised pharmacist/coordinator physical verification required.",
            ),
            expected_outcome="Segregation of expired stock from active dispensing inventory.",
            confidence_status=confidence_status,
        )

    if (
        expiry_risk == ExpiryRiskTier.UNKNOWN
        or projected_wastage is None
        or projected_consumed is None
    ):
        return BatchRecommendation(
            recommendation_id=recommendation_id,
            facility_id=facility_id,
            medicine_id=medicine.medicine_id,
            batch_id=batch_id,
            recommendation_type=RecommendationType.DATA_REVIEW_REQUIRED,
            affected_quantity=float(original_quantity),
            urgency=_urgency_from_risk(expiry_risk),
            reason=(
                "Forecast confidence or horizon coverage is insufficient to project FEFO "
                "consumption before expiry; manual inventory and demand review required."
            ),
            supporting_inputs=supporting,
            assumptions=("No missing demand was extrapolated or substituted with zero.",),
            prerequisites=(
                "Verify historical consumption logs and ensure a complete 31-day forecast.",
            ),
            expected_outcome="Validated demand baseline enabling reliable wastage estimation.",
            confidence_status=confidence_status,
        )

    if original_quantity == 0:
        return BatchRecommendation(
            recommendation_id=recommendation_id,
            facility_id=facility_id,
            medicine_id=medicine.medicine_id,
            batch_id=batch_id,
            recommendation_type=RecommendationType.NO_ACTION,
            affected_quantity=0.0,
            urgency=UrgencyLevel.LOW,
            reason="Batch has zero physical units remaining; no operational intervention needed.",
            supporting_inputs=supporting,
            assumptions=("Zero-quantity batch contributes no usable stock or wastage.",),
            prerequisites=(),
            expected_outcome="No wastage expected.",
            confidence_status=confidence_status,
        )

    if projected_wastage > MIN_POSITIVE_WASTAGE_THRESHOLD:
        if return_eligible:
            policy_ref = (
                supplier_return_policy.policy_reference
                if supplier_return_policy is not None and supplier_return_policy.policy_reference
                else "explicitly provided policy"
            )
            return BatchRecommendation(
                recommendation_id=recommendation_id,
                facility_id=facility_id,
                medicine_id=medicine.medicine_id,
                batch_id=batch_id,
                recommendation_type=RecommendationType.REVIEW_SUPPLIER_RETURN,
                affected_quantity=projected_wastage,
                urgency=_urgency_from_risk(expiry_risk),
                reason=(
                    f"Projected wastage is {projected_wastage:.2f} {medicine.unit} and an "
                    f"eligible supplier return policy ({policy_ref}) applies."
                ),
                supporting_inputs=supporting,
                assumptions=(
                    "FEFO consumption was already applied before estimating remaining wastage.",
                    "Supplier return acceptance remains subject to supplier inspection.",
                ),
                prerequisites=("Confirm batch packaging integrity and supplier RMA approval.",),
                expected_outcome=(
                    f"Potential recovery of up to {projected_wastage:.2f} {medicine.unit} via "
                    "authorised supplier return."
                ),
                confidence_status=confidence_status,
            )

        if days_until_expiry >= medicine.minimum_remaining_shelf_life_for_transfer:
            return BatchRecommendation(
                recommendation_id=recommendation_id,
                facility_id=facility_id,
                medicine_id=medicine.medicine_id,
                batch_id=batch_id,
                recommendation_type=RecommendationType.REVIEW_TRANSFER_OUT,
                affected_quantity=projected_wastage,
                urgency=_urgency_from_risk(expiry_risk),
                reason=(
                    f"Local FEFO demand leaves an estimated {projected_wastage:.2f} "
                    f"{medicine.unit} unused before expiry ({days_until_expiry} days left); "
                    "candidate for donor-side redistribution review."
                ),
                supporting_inputs=supporting,
                assumptions=(
                    "FEFO dispensing already prioritizes this batch locally.",
                    "Transfer feasibility is NOT yet verified for recipient demand or transit.",
                ),
                prerequisites=(
                    "Evaluate recipient facility demand, transit lead time, and minimum "
                    f"shelf life ({medicine.minimum_remaining_shelf_life_for_transfer} days) "
                    "in Module 03.",
                ),
                expected_outcome=(
                    f"Donor-side evaluation for redistributing up to {projected_wastage:.2f} "
                    f"{medicine.unit} before expiry."
                ),
                confidence_status=confidence_status,
            )

        if projected_consumed > MIN_POSITIVE_WASTAGE_THRESHOLD:
            return BatchRecommendation(
                recommendation_id=recommendation_id,
                facility_id=facility_id,
                medicine_id=medicine.medicine_id,
                batch_id=batch_id,
                recommendation_type=RecommendationType.PRIORITISE_USE,
                affected_quantity=projected_wastage,
                urgency=_urgency_from_risk(expiry_risk),
                reason=(
                    f"Remaining shelf life ({days_until_expiry} days) is below transfer threshold "
                    f"({medicine.minimum_remaining_shelf_life_for_transfer} days) with "
                    f"{projected_consumed:.2f} {medicine.unit} projected consumption; reinforce "
                    "strict FEFO picking operationally. Note: FEFO is already assumed in the "
                    f"projection, so operational priority alone does not reduce the "
                    f"{projected_wastage:.2f} {medicine.unit} mathematical wastage estimate."
                ),
                supporting_inputs=supporting,
                assumptions=(
                    "FEFO is already assumed in the baseline wastage calculation.",
                    "Short remaining shelf life precludes inter-facility transfer.",
                ),
                prerequisites=("Confirm physical shelf placement follows FEFO order.",),
                expected_outcome=(
                    "Prevent avoidable wastage beyond the FEFO baseline via strict picking "
                    "discipline."
                ),
                confidence_status=confidence_status,
            )

        return BatchRecommendation(
            recommendation_id=recommendation_id,
            facility_id=facility_id,
            medicine_id=medicine.medicine_id,
            batch_id=batch_id,
            recommendation_type=RecommendationType.DATA_REVIEW_REQUIRED,
            affected_quantity=projected_wastage,
            urgency=_urgency_from_risk(expiry_risk),
            reason=(
                f"Zero local consumption is projected and remaining shelf life "
                f"({days_until_expiry} days) is below the transfer minimum "
                f"({medicine.minimum_remaining_shelf_life_for_transfer} days); requires "
                "coordinator review."
            ),
            supporting_inputs=supporting,
            assumptions=("No supplier return entitlement is assumed without explicit policy.",),
            prerequisites=("Review clinical demand shifts or prepare controlled write-off.",),
            expected_outcome="Documented disposition decision by authorised personnel.",
            confidence_status=confidence_status,
        )

    if (
        days_until_expiry <= config.high_days_threshold
        and projected_consumed > MIN_POSITIVE_WASTAGE_THRESHOLD
    ):
        return BatchRecommendation(
            recommendation_id=recommendation_id,
            facility_id=facility_id,
            medicine_id=medicine.medicine_id,
            batch_id=batch_id,
            recommendation_type=RecommendationType.PRIORITISE_USE,
            affected_quantity=projected_consumed,
            urgency=UrgencyLevel.MEDIUM,
            reason=(
                f"Batch expires in {days_until_expiry} day(s) and relies on timely FEFO dispensing "
                f"of {projected_consumed:.2f} {medicine.unit} to achieve 0.00 projected wastage. "
                "Because the projection already assumes FEFO, this operational reinforcement "
                "preserves rather than further reduces the baseline wastage estimate."
            ),
            supporting_inputs=supporting,
            assumptions=("Actual dispensing adheres strictly to FEFO ordering.",),
            prerequisites=("Verify batch is staged at the front of the dispensing shelf.",),
            expected_outcome="Full consumption before expiry with zero projected wastage.",
            confidence_status=confidence_status,
        )

    return BatchRecommendation(
        recommendation_id=recommendation_id,
        facility_id=facility_id,
        medicine_id=medicine.medicine_id,
        batch_id=batch_id,
        recommendation_type=RecommendationType.NO_ACTION,
        affected_quantity=0.0,
        urgency=UrgencyLevel.LOW,
        reason=(
            "Batch is projected to be fully consumed or remain safely within shelf life "
            "with zero wastage."
        ),
        supporting_inputs=supporting,
        assumptions=("Normal FEFO consumption continues as forecast.",),
        prerequisites=(),
        expected_outcome="Zero projected expiry wastage.",
        confidence_status=confidence_status,
    )


def detect_expiring_batches(
    batch_results: Sequence[BatchExpiryResult],
    *,
    expiry_window_days: int = 30,
    include_zero_quantity: bool = False,
) -> tuple[ExpiringBatchAlert, ...]:
    """Identify batches approaching expiry within ``[0, expiry_window_days]`` inclusive.

    Sorted deterministically by:
    1. Risk severity (``EXPIRED < CRITICAL < HIGH < MEDIUM < UNKNOWN < LOW``)
    2. Days remaining until expiry ascending
    3. Projected wastage quantity descending
    4. Facility identifier ascending
    5. Medicine identifier ascending
    6. Batch identifier ascending

    Args:
        batch_results: Batch-level expiry analysis results.
        expiry_window_days: Forward inclusive window in days (default 30).
        include_zero_quantity: Whether to include depleted zero-quantity batches.

    Returns:
        Deterministically sorted tuple of ``ExpiringBatchAlert`` objects.
    """
    alerts = [
        ExpiringBatchAlert(
            facility_id=result.facility_id,
            medicine_id=result.medicine_id,
            batch_id=result.batch_id,
            days_until_expiry=result.days_until_expiry,
            expiry_date=result.expiry_date,
            original_quantity=result.original_quantity,
            projected_quantity_consumed=result.projected_consumed,
            projected_wastage=result.projected_wastage,
            projected_wastage_percentage=result.projected_wastage_percentage,
            expiry_risk=result.expiry_risk,
            recommendation_type=result.recommendation.recommendation_type,
        )
        for result in batch_results
        if 0 <= result.days_until_expiry <= expiry_window_days
        and (include_zero_quantity or result.original_quantity > 0)
    ]

    alerts.sort(
        key=lambda item: (
            EXPIRY_RISK_SEVERITY_RANK[item.expiry_risk],
            item.days_until_expiry,
            -(item.projected_wastage if item.projected_wastage is not None else -1.0),
            item.facility_id,
            item.medicine_id,
            item.batch_id,
        )
    )
    return tuple(alerts)
