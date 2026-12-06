def calculate_reorder_point(
    *,
    lead_time_demand: float,
    safety_stock: int,
) -> float:
    """Calculate exact Reorder Point: ``REORDER_POINT = LEAD_TIME_DEMAND + SAFETY_STOCK``."""
    return lead_time_demand + float(safety_stock)


def calculate_inventory_position(
    *,
    usable_on_hand: int,
    eligible_confirmed_inbound: int,
    explicitly_reserved_stock: int = 0,
) -> int:
    """Calculate ``INVENTORY_POSITION = USABLE_ON_HAND + ELIGIBLE_CONFIRMED_INBOUND - RESERVED``."""
    return usable_on_hand + eligible_confirmed_inbound - explicitly_reserved_stock


def is_reorder_triggered(
    *,
    inventory_position: int,
    reorder_point: float,
) -> bool:
    """Return True when ``CURRENT_INVENTORY_POSITION <= REORDER_POINT``."""
    return float(inventory_position) <= reorder_point
