import datetime
import re

from app.engine.decision_intelligence.domain import FactScalar, ValueType

_NUMBER_UNIT_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_.\-])"
    r"(?P<num>\d+(?:,\d{3})*(?:\.\d+)?)"
    r"(?:\s*(?P<unit>units?/day|units?|days?|%|capsules|tablets|vials|doses|bottles|packs))?",
    re.IGNORECASE,
)
_ISO_DATE_PATTERN = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def classify_value_type(value: FactScalar) -> ValueType:
    """Determine strict primitive type of a registered evidence scalar without coercion."""
    if value is None:
        return ValueType.MISSING
    if isinstance(value, bool):
        return ValueType.BOOLEAN
    if isinstance(value, int):
        return ValueType.INTEGER
    if isinstance(value, float):
        return ValueType.FLOAT
    if isinstance(value, datetime.date):
        return ValueType.DATE
    return ValueType.STRING


def format_allowed_representations(value: FactScalar, unit: str) -> tuple[str, ...]:
    """Produce canonical string representations permitted when rendering or checking claims."""
    if value is None:
        return ("unknown", "unavailable", "not available")
    if isinstance(value, bool):
        return ("true", "yes") if value else ("false", "no")
    if isinstance(value, datetime.date):
        return (value.isoformat(),)
    if isinstance(value, int):
        reps = [str(value), f"{value:,}", f"{value}.0", f"{value}.00"]
        if unit and unit != "none":
            reps.append(f"{value} {unit}")
            reps.append(f"{value:,} {unit}")
        return tuple(dict.fromkeys(reps))
    if isinstance(value, float):
        rounded_0 = f"{value:.0f}"
        rounded_1 = f"{value:.1f}"
        rounded_2 = f"{value:.2f}"
        exact = f"{value:g}"
        reps = [exact, rounded_0, rounded_1, rounded_2]
        if unit and unit != "none":
            reps.extend(
                [
                    f"{exact} {unit}",
                    f"{rounded_1} {unit}",
                    f"{rounded_2} {unit}",
                ]
            )
        return tuple(dict.fromkeys(reps))
    return (value,)


def canonical_value_key(value: FactScalar) -> str:
    """Stable canonical serialization of a scalar for deterministic hashing & comparison."""
    if value is None:
        return "NONE"
    if isinstance(value, bool):
        return f"BOOL:{value}"
    if isinstance(value, datetime.date):
        return f"DATE:{value.isoformat()}"
    if isinstance(value, int):
        return f"INT:{value}"
    if isinstance(value, float):
        return f"FLOAT:{value:.6f}"
    return f"STR:{value}"


def normalize_unit_token(raw_unit: str | None) -> str:
    """Normalize singular/plural unit variations for claim validation."""
    if not raw_unit:
        return ""
    lowered = raw_unit.strip().lower()
    if lowered in (
        "unit",
        "units",
        "capsule",
        "capsules",
        "tablet",
        "tablets",
        "vial",
        "vials",
        "dose",
        "doses",
    ):
        return "units"
    if lowered in ("unit/day", "units/day"):
        return "units/day"
    if lowered in ("day", "days"):
        return "days"
    return lowered


def extract_numeric_unit_mentions(text: str) -> tuple[tuple[float, str], ...]:
    """Extract numeric literals and adjacent unit tokens, skipping ISO date components."""
    date_spans = [m.span() for m in _ISO_DATE_PATTERN.finditer(text)]
    mentions: list[tuple[float, str]] = []
    for match in _NUMBER_UNIT_PATTERN.finditer(text):
        start, end = match.span()
        if any(ds <= start and end <= de for ds, de in date_spans):
            continue
        numeric_str = match.group("num").replace(",", "")
        parsed = float(numeric_str)
        norm_unit = normalize_unit_token(match.group("unit"))
        mentions.append((parsed, norm_unit))
    return tuple(mentions)


def extract_iso_dates(text: str) -> tuple[datetime.date, ...]:
    """Extract valid ISO-8601 calendar dates referenced in text."""
    dates: list[datetime.date] = []
    for match in _ISO_DATE_PATTERN.finditer(text):
        dates.append(datetime.date.fromisoformat(match.group(1)))
    return tuple(dates)
