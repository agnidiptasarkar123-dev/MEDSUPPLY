import datetime

from app.engine.redistribution.constants import RECEIVER_RISK_RANK
from app.engine.redistribution.domain import ReceiverCandidate


def receiver_ranking_key(
    receiver: ReceiverCandidate,
) -> tuple[int, datetime.date, int, str, str]:
    """Compute deterministic lexicographic priority key for eligible shortage receivers.

    Order:
    1. CRITICAL before HIGH
    2. Earlier predicted stockout date
    3. Greater shortage severity (``baseline_need_units`` descending)
    4. Stable facility identifier ascending
    5. Stable medicine identifier ascending
    """
    stockout_date = (
        receiver.predicted_stockout_date
        if receiver.predicted_stockout_date is not None
        else datetime.date.max
    )
    return (
        RECEIVER_RISK_RANK[receiver.current_risk_tier],
        stockout_date,
        -receiver.baseline_need_units,
        receiver.facility_id,
        receiver.medicine_id,
    )


def donor_candidate_ranking_key(
    *,
    can_single_donor_fulfill: bool,
    shortage_reduction_units: int,
    wastage_avoided_units: float,
    donor_remaining_surplus: int,
    transit_days: int,
    single_donor_total_feasible: int,
    from_facility_id: str,
    batch_id: str,
    link_id: str,
) -> tuple[int, int, float, int, int, int, str, str, str]:
    """Compute deterministic lexicographic ranking key for feasible donor-batch-link options.

    Enforces single-donor consolidation preference followed by shortage reduction,
    verified expiry wastage avoided, safe surplus, faster transit, and stable IDs.
    """
    return (
        0 if can_single_donor_fulfill else 1,
        -shortage_reduction_units,
        -round(wastage_avoided_units, 9),
        -donor_remaining_surplus,
        transit_days,
        -single_donor_total_feasible,
        from_facility_id,
        batch_id,
        link_id,
    )
