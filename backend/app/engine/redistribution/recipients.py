import datetime
import math
from collections.abc import Sequence

from app.engine.expiry.fefo import simulate_fefo
from app.engine.forecasting.domain import ForecastResponse, InventoryBatch
from app.engine.redistribution.constants import (
    CONFIDENCE_RANK,
    CONSERVATION_TOLERANCE,
    MIN_POSITIVE_VALUE,
)
from app.engine.redistribution.domain import (
    ConfirmedInboundShipment,
    ReceiverArrivalProjection,
    ReceiverCandidate,
    RedistributionConfig,
    RejectionReason,
)
from app.engine.redistribution.transport import compute_arrival_date
from app.engine.redistribution.validation import validate_forecast_window_coverage


def simulate_batches_with_confirmed_inbound(
    *,
    existing_batches: Sequence[InventoryBatch],
    confirmed_inbound: Sequence[ConfirmedInboundShipment],
    forecast: ForecastResponse,
    start_date: datetime.date,
    end_date: datetime.date,
) -> tuple[float, float, tuple[InventoryBatch, ...], dict[str, float]]:
    """Simulate FEFO over ``[start_date, end_date]`` including confirmed inbound milestones.

    Ensures confirmed inbound shipments never participate before their ``arrival_date``.

    Args:
        existing_batches: Receiver's current physical inventory batches.
        confirmed_inbound: Explicitly confirmed inbound shipments for this pair.
        forecast: Module 01 ``ForecastResponse`` covering ``[start_date, end_date]``.
        start_date: Inclusive simulation start date.
        end_date: Inclusive simulation end date.

    Returns:
        Tuple ``(total_consumed, total_unmet, surviving_batches, consumed_by_batch)``.
    """
    relevant_inbound = sorted(
        (
            s
            for s in confirmed_inbound
            if start_date <= s.arrival_date <= end_date and s.expiry_date >= s.arrival_date
        ),
        key=lambda s: (s.arrival_date, s.shipment_id),
    )

    if not relevant_inbound:
        sliced_forecasts = [
            p for p in forecast.daily_forecasts if start_date <= p.forecast_date <= end_date
        ]
        proj = simulate_fefo(
            batches=existing_batches,
            daily_forecasts=sliced_forecasts,
            as_of_date=start_date,
            simulation_end_date=end_date,
        )
        surviving = tuple(
            InventoryBatch(
                batch_id=outcome.batch_id,
                quantity=math.ceil(outcome.closing_usable_quantity),
                expiry_date=outcome.expiry_date,
            )
            for outcome in proj.batch_outcomes
            if (
                not outcome.is_already_expired
                and outcome.closing_usable_quantity > MIN_POSITIVE_VALUE
            )
        )
        consumed_map = {
            outcome.batch_id: outcome.projected_consumed
            for outcome in proj.batch_outcomes
            if not outcome.is_already_expired
        }
        return (proj.total_projected_consumption, proj.total_unmet_demand, surviving, consumed_map)

    milestones = sorted({s.arrival_date for s in relevant_inbound} | {start_date})
    active_pool: list[InventoryBatch] = list(existing_batches)
    total_consumed = 0.0
    total_unmet = 0.0
    consumed_by_batch: dict[str, float] = {}

    for idx, seg_start in enumerate(milestones):
        arriving_now = [s for s in relevant_inbound if s.arrival_date == seg_start]
        for shipment in arriving_now:
            active_pool.append(
                InventoryBatch(
                    batch_id=f"CONFIRMED-{shipment.shipment_id}",
                    quantity=shipment.quantity,
                    expiry_date=shipment.expiry_date,
                )
            )
        seg_end = (
            milestones[idx + 1] - datetime.timedelta(days=1)
            if idx + 1 < len(milestones)
            else end_date
        )
        seg_forecasts = [
            p for p in forecast.daily_forecasts if seg_start <= p.forecast_date <= seg_end
        ]
        seg_proj = simulate_fefo(
            batches=active_pool,
            daily_forecasts=seg_forecasts,
            as_of_date=seg_start,
            simulation_end_date=seg_end,
        )
        total_consumed += seg_proj.total_projected_consumption
        total_unmet += seg_proj.total_unmet_demand
        for outcome in seg_proj.batch_outcomes:
            consumed_by_batch[outcome.batch_id] = (
                consumed_by_batch.get(outcome.batch_id, 0.0) + outcome.projected_consumed
            )
        active_pool = [
            InventoryBatch(
                batch_id=outcome.batch_id,
                quantity=math.ceil(outcome.closing_usable_quantity),
                expiry_date=outcome.expiry_date,
            )
            for outcome in seg_proj.batch_outcomes
            if (
                not outcome.is_already_expired
                and outcome.closing_usable_quantity > MIN_POSITIVE_VALUE
            )
        ]

    return (total_consumed, total_unmet, tuple(active_pool), consumed_by_batch)


def project_receiver_at_arrival(
    *,
    forecast: ForecastResponse,
    existing_batches: Sequence[InventoryBatch],
    confirmed_inbound: Sequence[ConfirmedInboundShipment],
    transit_days: int,
    config: RedistributionConfig,
) -> ReceiverArrivalProjection:
    """Project recipient inventory position at arrival and calculate target integer need.

    Args:
        forecast: Module 01 ``ForecastResponse`` for the receiver facility-medicine pair.
        existing_batches: Receiver's current inventory batches.
        confirmed_inbound: Explicitly confirmed inbound shipments for this pair.
        transit_days: Positive transit duration on the candidate link.
        config: Centralized redistribution configuration.

    Returns:
        Immutable ``ReceiverArrivalProjection`` with need and timing feasibility.
    """
    as_of_date = forecast.as_of_date
    arrival_date = compute_arrival_date(as_of_date, transit_days)
    target_end_date = arrival_date + datetime.timedelta(days=config.target_cover_days - 1)

    if not validate_forecast_window_coverage(
        forecast.daily_forecasts,
        start_date=as_of_date,
        end_date=target_end_date,
    ):
        return ReceiverArrivalProjection(
            transit_days=transit_days,
            arrival_date=arrival_date,
            forecast_consumption_before_arrival=0.0,
            unmet_demand_before_arrival=0.0,
            projected_stock_at_arrival=0.0,
            target_demand=0.0,
            required_buffer=config.recipient_required_buffer_units,
            required_transfer_quantity=0,
            arrives_strictly_before_stockout=False,
            has_forecast_coverage=False,
            rejection_reason=RejectionReason.INSUFFICIENT_FORECAST_COVERAGE,
            explanation=(
                f"Receiver forecast does not cover target planning horizon through "
                f"{target_end_date.isoformat()}."
            ),
        )

    pre_arrival_end = arrival_date - datetime.timedelta(days=1)
    consumed_before, unmet_before, surviving_batches, _ = simulate_batches_with_confirmed_inbound(
        existing_batches=existing_batches,
        confirmed_inbound=confirmed_inbound,
        forecast=forecast,
        start_date=as_of_date,
        end_date=pre_arrival_end,
    )
    inbound_in_target_window = sum(
        s.quantity
        for s in confirmed_inbound
        if arrival_date <= s.arrival_date <= target_end_date and s.expiry_date >= s.arrival_date
    )
    projected_at_arrival = float(
        sum(batch.quantity for batch in surviving_batches) + inbound_in_target_window
    )

    target_demand = sum(
        point.predicted_units
        for point in forecast.daily_forecasts
        if arrival_date <= point.forecast_date <= target_end_date
    )
    raw_need = max(
        0.0,
        target_demand + config.recipient_required_buffer_units - projected_at_arrival,
    )
    required_qty = int(math.ceil(raw_need)) if raw_need > MIN_POSITIVE_VALUE else 0

    arrives_before_stockout = (
        forecast.predicted_stockout_date is not None
        and arrival_date < forecast.predicted_stockout_date
        and unmet_before <= CONSERVATION_TOLERANCE
    )

    if not arrives_before_stockout:
        rejection_reason: RejectionReason | None = RejectionReason.TRANSIT_TOO_SLOW
        explanation = (
            f"Arrival on {arrival_date.isoformat()} (transit_days={transit_days}) is not "
            f"strictly before predicted stockout {forecast.predicted_stockout_date} or incurs "
            f"unmet pre-arrival demand ({unmet_before:.2f})."
        )
    elif required_qty == 0:
        rejection_reason = RejectionReason.NO_REMAINING_RECIPIENT_NEED
        explanation = (
            f"Projected stock at arrival ({projected_at_arrival:.2f}) already satisfies "
            f"target demand ({target_demand:.2f}) + buffer "
            f"({config.recipient_required_buffer_units:.2f})."
        )
    else:
        rejection_reason = None
        explanation = (
            f"Arrival {arrival_date.isoformat()} precedes stockout "
            f"{forecast.predicted_stockout_date}; projected_at_arrival={projected_at_arrival:.2f}, "
            f"target_demand={target_demand:.2f}, required_qty={required_qty}."
        )

    return ReceiverArrivalProjection(
        transit_days=transit_days,
        arrival_date=arrival_date,
        forecast_consumption_before_arrival=consumed_before,
        unmet_demand_before_arrival=unmet_before,
        projected_stock_at_arrival=projected_at_arrival,
        target_demand=target_demand,
        required_buffer=config.recipient_required_buffer_units,
        required_transfer_quantity=required_qty,
        arrives_strictly_before_stockout=arrives_before_stockout,
        has_forecast_coverage=True,
        rejection_reason=rejection_reason,
        explanation=explanation,
    )


def assess_receiver_candidate(
    *,
    forecast: ForecastResponse,
    existing_batches: Sequence[InventoryBatch],
    confirmed_inbound: Sequence[ConfirmedInboundShipment],
    config: RedistributionConfig,
) -> ReceiverCandidate:
    """Determine whether a facility-medicine pair is an eligible shortage receiver.

    Default eligibility selects only ``CRITICAL`` and ``HIGH`` risk tiers with
    reliable forecast confidence and positive demand forecasts.

    Args:
        forecast: Module 01 ``ForecastResponse`` for the pair.
        existing_batches: Current inventory batches at the facility.
        confirmed_inbound: Explicitly confirmed inbound shipments for this pair.
        config: Centralized redistribution configuration.

    Returns:
        Immutable ``ReceiverCandidate`` explaining eligibility or rejection.
    """
    if forecast.risk_tier not in config.eligible_receiver_risk_tiers:
        return ReceiverCandidate(
            facility_id=forecast.facility_id,
            medicine_id=forecast.medicine_id,
            eligible=False,
            current_risk_tier=forecast.risk_tier,
            confidence_status=forecast.confidence_status,
            current_usable_stock=forecast.usable_stock,
            predicted_stockout_date=forecast.predicted_stockout_date,
            baseline_need_units=0,
            rejection_reason=RejectionReason.RECEIVER_NOT_AT_RISK,
            explanation=(
                f"Risk tier {forecast.risk_tier.value} is not in eligible receiver tiers "
                f"{tuple(t.value for t in config.eligible_receiver_risk_tiers)}."
            ),
        )

    if (
        CONFIDENCE_RANK[forecast.confidence_status]
        < CONFIDENCE_RANK[config.minimum_forecast_confidence]
        or forecast.forecast_daily_demand is None
    ):
        return ReceiverCandidate(
            facility_id=forecast.facility_id,
            medicine_id=forecast.medicine_id,
            eligible=False,
            current_risk_tier=forecast.risk_tier,
            confidence_status=forecast.confidence_status,
            current_usable_stock=forecast.usable_stock,
            predicted_stockout_date=forecast.predicted_stockout_date,
            baseline_need_units=0,
            rejection_reason=RejectionReason.FORECAST_CONFIDENCE_INSUFFICIENT,
            explanation=(
                f"Forecast confidence {forecast.confidence_status.value} is below minimum "
                f"required {config.minimum_forecast_confidence.value}."
            ),
        )

    target_end = forecast.as_of_date + datetime.timedelta(days=config.target_cover_days - 1)
    if not validate_forecast_window_coverage(
        forecast.daily_forecasts,
        start_date=forecast.as_of_date,
        end_date=target_end,
    ):
        return ReceiverCandidate(
            facility_id=forecast.facility_id,
            medicine_id=forecast.medicine_id,
            eligible=False,
            current_risk_tier=forecast.risk_tier,
            confidence_status=forecast.confidence_status,
            current_usable_stock=forecast.usable_stock,
            predicted_stockout_date=forecast.predicted_stockout_date,
            baseline_need_units=0,
            rejection_reason=RejectionReason.INSUFFICIENT_FORECAST_COVERAGE,
            explanation=(
                f"Forecast coverage does not extend through target horizon "
                f"{target_end.isoformat()}."
            ),
        )

    target_demand = sum(
        point.predicted_units
        for point in forecast.daily_forecasts
        if forecast.as_of_date <= point.forecast_date <= target_end
    )
    confirmed_before_end = sum(
        s.quantity
        for s in confirmed_inbound
        if forecast.as_of_date <= s.arrival_date <= target_end and s.expiry_date >= s.arrival_date
    )
    baseline_raw = max(
        0.0,
        target_demand
        + config.recipient_required_buffer_units
        - float(forecast.usable_stock + confirmed_before_end),
    )
    baseline_need = int(math.ceil(baseline_raw)) if baseline_raw > MIN_POSITIVE_VALUE else 0
    if baseline_need == 0:
        return ReceiverCandidate(
            facility_id=forecast.facility_id,
            medicine_id=forecast.medicine_id,
            eligible=False,
            current_risk_tier=forecast.risk_tier,
            confidence_status=forecast.confidence_status,
            current_usable_stock=forecast.usable_stock,
            predicted_stockout_date=forecast.predicted_stockout_date,
            baseline_need_units=0,
            rejection_reason=RejectionReason.NO_REMAINING_RECIPIENT_NEED,
            explanation=(
                "Existing usable stock plus confirmed inbound already meets target cover demand."
            ),
        )

    return ReceiverCandidate(
        facility_id=forecast.facility_id,
        medicine_id=forecast.medicine_id,
        eligible=True,
        current_risk_tier=forecast.risk_tier,
        confidence_status=forecast.confidence_status,
        current_usable_stock=forecast.usable_stock,
        predicted_stockout_date=forecast.predicted_stockout_date,
        baseline_need_units=baseline_need,
        rejection_reason=None,
        explanation=(
            f"Eligible receiver in {forecast.risk_tier.value} risk "
            f"(usable_stock={forecast.usable_stock}, stockout={forecast.predicted_stockout_date}, "
            f"baseline_need={baseline_need})."
        ),
    )
