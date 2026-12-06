import datetime
import math
from collections.abc import Sequence

from app.engine.expiry.domain import (
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    FacilityMedicineExpirySummary,
    RecommendationType,
)
from app.engine.forecasting.constants import HIGH_DAYS_OF_COVER_MAX
from app.engine.forecasting.domain import (
    DailyConsumptionRecord,
    ForecastResponse,
    RiskTier,
)
from app.engine.forecasting.risk import calculate_days_of_cover, classify_risk
from app.engine.redistribution.constants import CONFIDENCE_RANK
from app.engine.redistribution.domain import (
    DonorBatchCandidate,
    DonorCandidate,
    RedistributionConfig,
    RejectionReason,
    SafetyStockOverride,
    SafetyStockStatus,
)
from app.engine.redistribution.safety_stock import calculate_safety_stock
from app.engine.redistribution.validation import validate_forecast_window_coverage


def _cap_surplus_for_post_transfer_safety(
    usable_stock: int,
    candidate_surplus: int,
    forecast_daily_demand: float,
) -> int:
    """Ensure post-transfer donor stockout risk stays strictly above HIGH (days_of_cover > 7)."""
    if candidate_surplus <= 0 or forecast_daily_demand <= 0.0:
        return max(0, candidate_surplus)

    min_safe_remaining = math.floor(HIGH_DAYS_OF_COVER_MAX * forecast_daily_demand) + 1
    max_safe_transfer = max(0, usable_stock - min_safe_remaining)
    capped = min(candidate_surplus, max_safe_transfer)
    while capped > 0:
        post_doc = calculate_days_of_cover(usable_stock - capped, forecast_daily_demand)
        if classify_risk(post_doc) not in (RiskTier.CRITICAL, RiskTier.HIGH):
            break
        capped -= 1
    return capped


def assess_donor_candidate(
    *,
    forecast: ForecastResponse,
    expiry_summary: FacilityMedicineExpirySummary,
    medicine: ExpiryMedicineInfo,
    historical_records: Sequence[DailyConsumptionRecord] | None,
    safety_stock_override: SafetyStockOverride | None,
    config: RedistributionConfig,
) -> DonorCandidate:
    """Assess donor eligibility, safety-stock reserve, safe surplus, and prioritized batches.

    Protected reserve rule:
        ``DONOR_PROTECTED_RESERVE = MAX(SAFETY_STOCK, FORECAST_DEMAND_DURING_PROTECTION_HORIZON)``
        ``DONOR_SURPLUS = MAX(0, floor(USABLE_STOCK - DONOR_PROTECTED_RESERVE))``
    Further capped so post-transfer donor risk never enters ``HIGH`` or ``CRITICAL``.

    Args:
        forecast: Module 01 ``ForecastResponse`` for the donor pair.
        expiry_summary: Module 02 ``FacilityMedicineExpirySummary`` for the donor pair.
        medicine: Medicine contract including transfer shelf-life threshold.
        historical_records: Historical daily consumption records for safety-stock std.
        safety_stock_override: Optional explicit safety-stock override.
        config: Centralized redistribution configuration.

    Returns:
        Immutable ``DonorCandidate`` with safe surplus and prioritized batch list.
    """
    as_of_date = forecast.as_of_date

    def _ineligible(
        reason: RejectionReason,
        explanation: str,
        *,
        safety_units: int | None = None,
        prot_demand: float | None = None,
        reserve: float | None = None,
    ) -> DonorCandidate:
        return DonorCandidate(
            facility_id=forecast.facility_id,
            medicine_id=forecast.medicine_id,
            eligible=False,
            usable_stock=forecast.usable_stock,
            safety_stock_units=safety_units,
            protection_horizon_demand=prot_demand,
            protected_reserve=reserve,
            safe_surplus_units=0,
            risk_tier=forecast.risk_tier,
            confidence_status=forecast.confidence_status,
            eligible_batches=(),
            rejected_batch_reasons=(),
            rejection_reason=reason,
            explanation=explanation,
        )

    if forecast.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH):
        return _ineligible(
            RejectionReason.DONOR_AT_RISK,
            f"Facility is in {forecast.risk_tier.value} stockout risk and cannot donate stock.",
        )

    if (
        forecast.risk_tier == RiskTier.UNKNOWN
        or forecast.forecast_daily_demand is None
        or CONFIDENCE_RANK[forecast.confidence_status]
        < CONFIDENCE_RANK[config.minimum_forecast_confidence]
    ):
        return _ineligible(
            RejectionReason.FORECAST_CONFIDENCE_INSUFFICIENT,
            (
                f"Donor forecast confidence ({forecast.confidence_status.value}) or risk "
                f"({forecast.risk_tier.value}) is insufficient to verify safe surplus."
            ),
        )

    if (
        expiry_summary.overall_expiry_status == ExpiryRiskTier.UNKNOWN
        or expiry_summary.total_projected_wastage is None
    ):
        return _ineligible(
            RejectionReason.EXPIRY_DATA_UNKNOWN,
            (
                "Donor expiry projection is UNKNOWN; cannot transfer without verified batch "
                "expiry status."
            ),
        )

    prot_end = as_of_date + datetime.timedelta(days=config.donor_protection_horizon_days - 1)
    if not validate_forecast_window_coverage(
        forecast.daily_forecasts,
        start_date=as_of_date,
        end_date=prot_end,
    ):
        return _ineligible(
            RejectionReason.INSUFFICIENT_FORECAST_COVERAGE,
            (f"Donor forecast does not cover protection horizon through {prot_end.isoformat()}."),
        )

    safety_result = calculate_safety_stock(
        facility_id=forecast.facility_id,
        medicine_id=forecast.medicine_id,
        as_of_date=as_of_date,
        historical_records=historical_records,
        z_score=config.safety_stock_z_score,
        protection_horizon_days=config.donor_protection_horizon_days,
        min_observations=config.min_safety_stock_observations,
        override=safety_stock_override,
    )
    if (
        safety_result.status == SafetyStockStatus.UNKNOWN
        or safety_result.safety_stock_units is None
    ):
        return _ineligible(
            RejectionReason.FORECAST_CONFIDENCE_INSUFFICIENT,
            f"Safety stock unavailable: {safety_result.explanation}",
        )

    protection_demand = sum(
        point.predicted_units
        for point in forecast.daily_forecasts
        if as_of_date <= point.forecast_date <= prot_end
    )
    safety_units = safety_result.safety_stock_units
    protected_reserve = max(float(safety_units), protection_demand)

    if forecast.usable_stock <= safety_units:
        return _ineligible(
            RejectionReason.BELOW_SAFETY_STOCK,
            (
                f"Usable stock ({forecast.usable_stock}) does not exceed donor safety stock "
                f"({safety_units})."
            ),
            safety_units=safety_units,
            prot_demand=protection_demand,
            reserve=protected_reserve,
        )

    raw_surplus = max(0, math.floor(float(forecast.usable_stock) - protected_reserve))
    safe_surplus = _cap_surplus_for_post_transfer_safety(
        forecast.usable_stock,
        raw_surplus,
        forecast.forecast_daily_demand,
    )
    if safe_surplus <= 0:
        return _ineligible(
            RejectionReason.INSUFFICIENT_DONOR_SURPLUS,
            (
                f"Usable stock ({forecast.usable_stock}) leaves 0 safe surplus above "
                f"protected reserve ({protected_reserve:.2f}) and post-transfer safety floor."
            ),
            safety_units=safety_units,
            prot_demand=protection_demand,
            reserve=protected_reserve,
        )

    eligible_batches: list[DonorBatchCandidate] = []
    rejected_batches: list[tuple[str, RejectionReason, str]] = []

    for batch_res in expiry_summary.batch_results:
        if batch_res.days_until_expiry < 0 or batch_res.expiry_risk == ExpiryRiskTier.EXPIRED:
            rejected_batches.append(
                (
                    batch_res.batch_id,
                    RejectionReason.BATCH_EXPIRED,
                    f"Batch {batch_res.batch_id} is already expired ({batch_res.expiry_date}).",
                )
            )
            continue
        if batch_res.original_quantity <= 0:
            continue
        assert batch_res.projected_wastage is not None
        if batch_res.days_until_expiry < medicine.minimum_remaining_shelf_life_for_transfer:
            rejected_batches.append(
                (
                    batch_res.batch_id,
                    RejectionReason.INSUFFICIENT_SHELF_LIFE,
                    (
                        f"Batch {batch_res.batch_id} has {batch_res.days_until_expiry} days left, "
                        f"below minimum transfer shelf life "
                        f"({medicine.minimum_remaining_shelf_life_for_transfer} days)."
                    ),
                )
            )
            continue

        is_transfer_out = (
            batch_res.recommendation.recommendation_type == RecommendationType.REVIEW_TRANSFER_OUT
        )
        eligible_batches.append(
            DonorBatchCandidate(
                facility_id=batch_res.facility_id,
                medicine_id=batch_res.medicine_id,
                batch_id=batch_res.batch_id,
                quantity=batch_res.original_quantity,
                expiry_date=batch_res.expiry_date,
                days_until_expiry=batch_res.days_until_expiry,
                projected_wastage=batch_res.projected_wastage,
                expiry_risk=batch_res.expiry_risk,
                recommendation_type=batch_res.recommendation.recommendation_type,
                is_transfer_out_priority=is_transfer_out,
            )
        )

    if not eligible_batches:
        primary_reason = (
            rejected_batches[0][1]
            if rejected_batches
            else RejectionReason.INSUFFICIENT_DONOR_SURPLUS
        )
        return DonorCandidate(
            facility_id=forecast.facility_id,
            medicine_id=forecast.medicine_id,
            eligible=False,
            usable_stock=forecast.usable_stock,
            safety_stock_units=safety_units,
            protection_horizon_demand=protection_demand,
            protected_reserve=protected_reserve,
            safe_surplus_units=0,
            risk_tier=forecast.risk_tier,
            confidence_status=forecast.confidence_status,
            eligible_batches=(),
            rejected_batch_reasons=tuple(rejected_batches),
            rejection_reason=primary_reason,
            explanation=(
                f"Safe surplus is {safe_surplus} units, but no batches pass expiry and "
                "minimum shelf-life eligibility."
            ),
        )

    eligible_batches.sort(
        key=lambda b: (
            0 if b.is_transfer_out_priority else 1,
            -b.projected_wastage,
            b.expiry_date,
            b.batch_id,
        )
    )

    return DonorCandidate(
        facility_id=forecast.facility_id,
        medicine_id=forecast.medicine_id,
        eligible=True,
        usable_stock=forecast.usable_stock,
        safety_stock_units=safety_units,
        protection_horizon_demand=protection_demand,
        protected_reserve=protected_reserve,
        safe_surplus_units=safe_surplus,
        risk_tier=forecast.risk_tier,
        confidence_status=forecast.confidence_status,
        eligible_batches=tuple(eligible_batches),
        rejected_batch_reasons=tuple(rejected_batches),
        rejection_reason=None,
        explanation=(
            f"Eligible donor: usable={forecast.usable_stock}, safety_stock={safety_units}, "
            f"protection_demand={protection_demand:.2f}, "
            f"protected_reserve={protected_reserve:.2f}, safe_surplus={safe_surplus}."
        ),
    )
