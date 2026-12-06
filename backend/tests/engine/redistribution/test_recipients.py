import datetime

import pytest
from app.engine.forecasting import ConfidenceStatus, InventoryBatch, RiskTier
from app.engine.redistribution import (
    ConfirmedInboundShipment,
    RedistributionConfig,
    RejectionReason,
    assess_receiver_candidate,
    project_receiver_at_arrival,
)

from tests.engine.redistribution.helpers import make_forecast


def test_assess_receiver_candidate_eligibility_and_rejections():
    as_of = datetime.date(2026, 4, 1)
    cfg = RedistributionConfig()

    # LOW / MEDIUM / UNKNOWN excluded by default
    for tier in [RiskTier.LOW, RiskTier.MEDIUM, RiskTier.UNKNOWN]:
        fc = make_forecast(
            facility_id="F1",
            medicine_id="M1",
            as_of_date=as_of,
            usable_stock=200,
            daily_demands=[10.0] * 30,
            risk_override=tier,
        )
        res = assess_receiver_candidate(
            forecast=fc, existing_batches=(), confirmed_inbound=(), config=cfg
        )
        assert res.eligible is False
        assert res.rejection_reason == RejectionReason.RECEIVER_NOT_AT_RISK

    # INSUFFICIENT_DATA rejected
    fc_insuff = make_forecast(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=10,
        daily_demands=[],
        confidence=ConfidenceStatus.INSUFFICIENT_DATA,
        risk_override=RiskTier.CRITICAL,
    )
    res_insuff = assess_receiver_candidate(
        forecast=fc_insuff, existing_batches=(), confirmed_inbound=(), config=cfg
    )
    assert res_insuff.rejection_reason == RejectionReason.FORECAST_CONFIDENCE_INSUFFICIENT

    # Forecast too short for target_cover_days=14
    fc_short = make_forecast(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 10,
    )
    res_short = assess_receiver_candidate(
        forecast=fc_short, existing_batches=(), confirmed_inbound=(), config=cfg
    )
    assert res_short.rejection_reason == RejectionReason.INSUFFICIENT_FORECAST_COVERAGE

    # Already covered by confirmed inbound
    fc_crit = make_forecast(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 30,
    )
    res_covered = assess_receiver_candidate(
        forecast=fc_crit,
        existing_batches=(),
        confirmed_inbound=(
            ConfirmedInboundShipment(
                shipment_id="S1",
                to_facility_id="F1",
                medicine_id="M1",
                quantity=200,
                arrival_date=as_of + datetime.timedelta(days=1),
                expiry_date=as_of + datetime.timedelta(days=40),
            ),
        ),
        config=cfg,
    )
    assert res_covered.rejection_reason == RejectionReason.NO_REMAINING_RECIPIENT_NEED

    # Valid CRITICAL receiver
    res_ok = assess_receiver_candidate(
        forecast=fc_crit, existing_batches=(), confirmed_inbound=(), config=cfg
    )
    assert res_ok.eligible is True
    assert res_ok.baseline_need_units == 120


def test_project_receiver_at_arrival_timing_need_and_confirmed_inbound():
    as_of = datetime.date(2026, 4, 1)
    cfg = RedistributionConfig(target_cover_days=14, recipient_required_buffer_units=5.0)
    fc = make_forecast(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=40,
        daily_demands=[10.0] * 30,
    )
    batches = (
        InventoryBatch(batch_id="B1", quantity=40, expiry_date=as_of + datetime.timedelta(days=30)),
    )

    # Transit 2 days (< stockout at day 4): consumes 20 before arrival, 20 left at arrival
    # Target 14d = 140 + 5 buffer - 20 = 125
    proj_ok = project_receiver_at_arrival(
        forecast=fc, existing_batches=batches, confirmed_inbound=(), transit_days=2, config=cfg
    )
    assert proj_ok.rejection_reason is None
    assert proj_ok.projected_stock_at_arrival == pytest.approx(20.0)
    assert proj_ok.required_transfer_quantity == 125

    # Confirmed inbound arriving day 1 covers arrival need
    proj_confirmed = project_receiver_at_arrival(
        forecast=fc,
        existing_batches=batches,
        confirmed_inbound=(
            ConfirmedInboundShipment(
                shipment_id="S1",
                to_facility_id="F1",
                medicine_id="M1",
                quantity=200,
                arrival_date=as_of + datetime.timedelta(days=1),
                expiry_date=as_of + datetime.timedelta(days=40),
            ),
        ),
        transit_days=2,
        config=cfg,
    )
    assert proj_confirmed.rejection_reason == RejectionReason.NO_REMAINING_RECIPIENT_NEED

    # Transit 4 days (>= predicted_stockout_date at day 4): TRANSIT_TOO_SLOW
    proj_slow = project_receiver_at_arrival(
        forecast=fc, existing_batches=batches, confirmed_inbound=(), transit_days=4, config=cfg
    )
    assert proj_slow.rejection_reason == RejectionReason.TRANSIT_TOO_SLOW

    # Transit 20 days exceeds 30-day forecast horizon: INSUFFICIENT_FORECAST_COVERAGE
    proj_uncovered = project_receiver_at_arrival(
        forecast=fc, existing_batches=batches, confirmed_inbound=(), transit_days=20, config=cfg
    )
    assert proj_uncovered.rejection_reason == RejectionReason.INSUFFICIENT_FORECAST_COVERAGE
