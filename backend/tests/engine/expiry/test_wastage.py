import datetime

import pytest
from app.engine.expiry import (
    BatchSimulationOutcome,
    ExpiryInvariantError,
    FEFOProjection,
    calculate_batch_wastage_percentage,
    calculate_wastage_rate,
    verify_inventory_conservation,
)


def _sample_projection(
    *,
    opening: int = 100,
    consumed: float = 60.0,
    wasted: float = 20.0,
    closing: float = 20.0,
    batch_wasted: float = 20.0,
) -> FEFOProjection:
    as_of = datetime.date(2026, 4, 1)
    return FEFOProjection(
        as_of_date=as_of,
        simulation_start_date=as_of,
        simulation_end_date=as_of + datetime.timedelta(days=30),
        opening_usable_inventory=opening,
        already_expired_inventory=0,
        total_expected_demand=60.0,
        total_projected_consumption=consumed,
        total_projected_wastage=wasted,
        total_unmet_demand=0.0,
        closing_usable_inventory=closing,
        batch_outcomes=(
            BatchSimulationOutcome(
                batch_id="B-1",
                expiry_date=as_of + datetime.timedelta(days=10),
                original_quantity=opening,
                is_already_expired=False,
                projected_consumed=consumed,
                projected_wastage=batch_wasted,
                closing_usable_quantity=closing,
            ),
        ),
        daily_ledger=(),
    )


def test_verify_inventory_conservation_passes_and_catches_violations():
    verify_inventory_conservation(_sample_projection())

    with pytest.raises(ExpiryInvariantError, match="Negative inventory"):
        verify_inventory_conservation(_sample_projection(consumed=-1.0))

    with pytest.raises(ExpiryInvariantError, match="conservation failed"):
        verify_inventory_conservation(_sample_projection(closing=25.0))

    with pytest.raises(ExpiryInvariantError, match="Batch wastage sum"):
        verify_inventory_conservation(_sample_projection(batch_wasted=15.0))


def test_wastage_percentage_and_rate_calculations():
    assert calculate_batch_wastage_percentage(None, 100) is None
    assert calculate_batch_wastage_percentage(10.0, 0) is None
    assert calculate_batch_wastage_percentage(0.0, 100) == 0.0
    assert calculate_batch_wastage_percentage(25.0, 100) == pytest.approx(25.0)

    assert calculate_wastage_rate(None, 100) is None
    assert calculate_wastage_rate(10.0, 0) is None
    assert calculate_wastage_rate(0.0, 100) == 0.0
    assert calculate_wastage_rate(25.0, 100) == pytest.approx(0.25)
