from collections.abc import Sequence

from app.engine.procurement.domain import RejectedSupplierAlternative, SupplierOption


def rank_suppliers(
    suppliers: Sequence[SupplierOption],
    *,
    required_quantity: float = 0.0,
) -> tuple[SupplierOption, ...]:
    """Deterministically rank supplier options without inventing pricing data.

    Ordering criteria:
    1. Shorter ``lead_time_days`` ascending
    2. Ability to fulfill ``required_quantity`` (``maximum_order_quantity is None or >= required``)
    3. Lower ``minimum_order_quantity`` ascending
    4. Smaller ``order_multiple`` ascending
    5. Longer ``minimum_shelf_life_on_delivery`` descending
    6. ``supplier_id`` ascending (stable deterministic tie-breaker)

    Args:
        suppliers: Sequence of validated ``SupplierOption`` records for one medicine.
        required_quantity: Optional target order quantity to evaluate capacity suitability.

    Returns:
        Sorted tuple of ``SupplierOption`` objects.
    """
    return tuple(
        sorted(
            suppliers,
            key=lambda s: (
                s.lead_time_days,
                0
                if (
                    s.maximum_order_quantity is None
                    or float(s.maximum_order_quantity) >= required_quantity
                )
                else 1,
                s.minimum_order_quantity,
                s.order_multiple,
                -(
                    s.minimum_shelf_life_on_delivery
                    if s.minimum_shelf_life_on_delivery is not None
                    else -1
                ),
                s.supplier_id,
            ),
        )
    )


def select_primary_supplier(
    suppliers: Sequence[SupplierOption],
    *,
    required_quantity: float = 0.0,
) -> tuple[SupplierOption | None, tuple[RejectedSupplierAlternative, ...]]:
    """Select the primary supplier deterministically and record unselected alternatives.

    Args:
        suppliers: Candidate ``SupplierOption`` records for one medicine.
        required_quantity: Target order quantity for capacity preference.

    Returns:
        Tuple ``(selected_supplier_or_none, rejected_alternatives)``.
    """
    if not suppliers:
        return (None, ())
    ranked = rank_suppliers(suppliers, required_quantity=required_quantity)
    selected = ranked[0]
    alternatives = tuple(
        RejectedSupplierAlternative(
            supplier_id=alt.supplier_id,
            lead_time_days=alt.lead_time_days,
            reason=(
                f"Ranked behind primary supplier {selected.supplier_id} "
                f"(lead_time={selected.lead_time_days}d vs {alt.lead_time_days}d, "
                f"MOQ={alt.minimum_order_quantity}, max={alt.maximum_order_quantity})."
            ),
        )
        for alt in ranked[1:]
    )
    return (selected, alternatives)
