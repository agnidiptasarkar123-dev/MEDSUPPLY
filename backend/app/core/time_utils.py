import datetime
import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_DISPLAY_TIMEZONE: str = "Asia/Kolkata"


def resolve_display_timezone(tz_name: str | None = None) -> ZoneInfo:
    """Resolve configured IANA timezone safely, defaulting to Asia/Kolkata."""
    candidate = (
        tz_name or os.environ.get("MEDSUPPLY_DISPLAY_TIMEZONE") or DEFAULT_DISPLAY_TIMEZONE
    ).strip()
    try:
        return ZoneInfo(candidate)
    except ZoneInfoNotFoundError:
        return ZoneInfo(DEFAULT_DISPLAY_TIMEZONE)


def current_utc_timestamp() -> datetime.datetime:
    """Return timezone-aware UTC timestamp (supports frozen test clock override)."""
    frozen_iso = os.environ.get("MEDSUPPLY_FROZEN_UTC_NOW", "").strip()
    if frozen_iso:
        parsed = datetime.datetime.fromisoformat(frozen_iso.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=datetime.UTC)
        return parsed.astimezone(datetime.UTC)
    return datetime.datetime.now(datetime.UTC)


def format_utc_iso(dt: datetime.datetime) -> str:
    """Serialize any datetime consistently in canonical UTC Z format."""
    aware = dt.replace(tzinfo=datetime.UTC) if dt.tzinfo is None else dt.astimezone(datetime.UTC)
    return aware.isoformat().replace("+00:00", "Z")


def format_display_timestamp(
    dt: datetime.datetime,
    *,
    tz_name: str | None = None,
) -> str:
    """Format a UTC timestamp in the configured display timezone (default Asia/Kolkata)."""
    tz = resolve_display_timezone(tz_name)
    aware = dt.replace(tzinfo=datetime.UTC) if dt.tzinfo is None else dt.astimezone(datetime.UTC)
    return aware.astimezone(tz).isoformat()


def resolve_demo_reference_date(*, tz_name: str | None = None) -> datetime.date:
    """Determine regional demo reference date from explicit override or local Asia/Kolkata clock."""
    override_date = os.environ.get("MEDSUPPLY_DEMO_AS_OF_DATE", "").strip()
    if override_date:
        return datetime.date.fromisoformat(override_date)
    tz = resolve_display_timezone(tz_name)
    return current_utc_timestamp().astimezone(tz).date()
