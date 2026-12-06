import datetime
from collections.abc import Sequence

from app.engine.forecasting.validation import validate_date_value
from app.engine.redistribution.domain import TransitLink
from app.engine.redistribution.validation import validate_positive_int


def compute_arrival_date(as_of_date: datetime.date, transit_days: int) -> datetime.date:
    """Compute arrival date at the beginning of ``as_of_date + transit_days``.

    Departure occurs at the beginning of ``as_of_date``. For ``transit_days = 1``,
    arrival occurs at the beginning of ``as_of_date + 1 day``.

    Args:
        as_of_date: Snapshot and dispatch date ``D``.
        transit_days: Positive integer transit duration.

    Returns:
        Calendar date of arrival at destination facility.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    days = validate_positive_int(transit_days, "transit_days")
    return ref_date + datetime.timedelta(days=days)


def compute_remaining_shelf_life(
    expiry_date: datetime.date,
    arrival_date: datetime.date,
) -> int:
    """Compute whole calendar days of shelf life remaining upon arrival.

    Formula:
        ``REMAINING_SHELF_LIFE = (expiry_date - arrival_date).days``

    Args:
        expiry_date: Batch expiry date.
        arrival_date: Expected shipment arrival date.

    Returns:
        Integer calendar days remaining on arrival (negative if expired before arrival).
    """
    exp = validate_date_value(expiry_date, "expiry_date")
    arr = validate_date_value(arrival_date, "arrival_date")
    return (exp - arr).days


def index_transit_links(
    links: Sequence[TransitLink],
) -> dict[tuple[str, str], tuple[TransitLink, ...]]:
    """Index directed transit links by ``(from_facility_id, to_facility_id)`` deterministically.

    Never assumes reverse edges exist. Within any directed pair, links are ordered
    by ``(transit_days ASC, -max_units ASC, link_id ASC)``.

    Args:
        links: Sequence of validated ``TransitLink`` objects.

    Returns:
        Mapping from ``(from_facility_id, to_facility_id)`` to sorted link tuples.
    """
    grouped: dict[tuple[str, str], list[TransitLink]] = {}
    for link in links:
        grouped.setdefault((link.from_facility_id, link.to_facility_id), []).append(link)

    return {
        edge: tuple(
            sorted(edge_links, key=lambda lnk: (lnk.transit_days, -lnk.max_units, lnk.link_id))
        )
        for edge, edge_links in sorted(grouped.items())
    }
