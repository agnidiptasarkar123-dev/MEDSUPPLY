from enum import StrEnum

ENGINE_NAME: str = "medsupply_reporting_intelligence"
ENGINE_VERSION: str = "0.9.0"
MODULE_CONTRACT_VERSION: str = "1.0.0"
EXPORT_JSON_SCHEMA_VERSION: str = "1.0.0"

SOURCE_MODULE_VERSIONS: dict[str, str] = {
    "forecasting": "01",
    "expiry": "02",
    "redistribution": "03",
    "procurement": "04",
    "decision_intelligence": "05",
    "workflow": "06",
    "digital_twin": "07",
    "network_intelligence": "08",
}

DEFAULT_PAGE_SIZE: int = 25
MAX_PAGE_SIZE: int = 100
MAX_FACILITIES: int = 250
MAX_MEDICINES: int = 500
FLOAT_TOLERANCE: float = 1e-9

CSV_FORMULA_PREFIX: str = "'"
CSV_DANGEROUS_PREFIX_CHARS: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")

SENSITIVE_KEY_MARKERS: frozenset[str] = frozenset(
    {
        "password",
        "password_hash",
        "secret",
        "jwt",
        "token",
        "access_token",
        "refresh_token",
        "cookie",
        "csrf",
        "csrf_token",
        "session_id",
        "token_jti",
        "authorization",
        "api_key",
        "private_key",
        "created_by_user_id",
        "decided_by_user_id",
        "actor_user_id",
    }
)


class EpistemicClassification(StrEnum):
    """Strict epistemic status attached to every displayed Module 09 metric or claim."""

    OBSERVED = "OBSERVED"
    CALCULATED = "CALCULATED"
    PROJECTED = "PROJECTED"
    PROPOSED = "PROPOSED"
    CONFIRMED = "CONFIRMED"
    HYPOTHETICAL = "HYPOTHETICAL"
    UNKNOWN = "UNKNOWN"


class ReportSourceModule(StrEnum):
    """Authoritative upstream engine identifiers spanning Modules 01-09."""

    MODULE_01_FORECASTING = "MODULE_01_FORECASTING"
    MODULE_02_EXPIRY = "MODULE_02_EXPIRY"
    MODULE_03_REDISTRIBUTION = "MODULE_03_REDISTRIBUTION"
    MODULE_04_PROCUREMENT = "MODULE_04_PROCUREMENT"
    MODULE_05_DECISION_INTELLIGENCE = "MODULE_05_DECISION_INTELLIGENCE"
    MODULE_06_WORKFLOW = "MODULE_06_WORKFLOW"
    MODULE_07_DIGITAL_TWIN = "MODULE_07_DIGITAL_TWIN"
    MODULE_08_NETWORK_INTELLIGENCE = "MODULE_08_NETWORK_INTELLIGENCE"
    MODULE_09_REPORTING = "MODULE_09_REPORTING"


class ReportCategory(StrEnum):
    """Supported Module 09 analytical report categories."""

    EXECUTIVE_OVERVIEW = "EXECUTIVE_OVERVIEW"
    FACILITY_PERFORMANCE = "FACILITY_PERFORMANCE"
    MEDICINE_INTELLIGENCE = "MEDICINE_INTELLIGENCE"
    STOCKOUT_AND_EXPIRY = "STOCKOUT_AND_EXPIRY"
    REDISTRIBUTION_PERFORMANCE = "REDISTRIBUTION_PERFORMANCE"
    PROCUREMENT_ANALYSIS = "PROCUREMENT_ANALYSIS"
    SUPPLIER_PERFORMANCE = "SUPPLIER_PERFORMANCE"
    SCENARIO_COMPARISON = "SCENARIO_COMPARISON"
    NETWORK_VULNERABILITY = "NETWORK_VULNERABILITY"
    GOVERNANCE_AND_AUDIT = "GOVERNANCE_AND_AUDIT"
    DATA_QUALITY = "DATA_QUALITY"


class AuditVerificationState(StrEnum):
    """Explicit verification state separating verified, failed, and unverified chains."""

    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    NOT_VERIFIED = "NOT_VERIFIED"


class MonetaryAvailabilityStatus(StrEnum):
    """Explicit marker when no upstream supplier pricing or cost data exists."""

    UNAVAILABLE_NO_COST_DATA = "UNAVAILABLE_NO_COST_DATA"


class ComparisonPolarity(StrEnum):
    """Directionality convention interpreting historical report metric deltas safely."""

    LOWER_IS_BETTER = "LOWER_IS_BETTER"
    HIGHER_IS_BETTER = "HIGHER_IS_BETTER"
    CONTEXTUAL = "CONTEXTUAL"


class DeltaAssessment(StrEnum):
    """Deterministic assessment label for historical report comparisons."""

    IMPROVED = "IMPROVED"
    REGRESSED = "REGRESSED"
    UNCHANGED = "UNCHANGED"
    CONTEXTUAL_CHANGE = "CONTEXTUAL_CHANGE"
    UNDEFINED = "UNDEFINED"


class CsvTableType(StrEnum):
    """Supported flat CSV export tables."""

    EXECUTIVE_KPI = "EXECUTIVE_KPI"
    FACILITY = "FACILITY"
    MEDICINE = "MEDICINE"
    STOCKOUT = "STOCKOUT"
    EXPIRY_BATCH = "EXPIRY_BATCH"
    REDISTRIBUTION = "REDISTRIBUTION"
    PROCUREMENT = "PROCUREMENT"
    SUPPLIER = "SUPPLIER"
    BOTTLENECK = "BOTTLENECK"
    DATA_QUALITY = "DATA_QUALITY"


class PdfCapabilityStatus(StrEnum):
    """Availability and execution state of optional PDF export rendering."""

    AVAILABLE = "AVAILABLE"
    UNAVAILABLE_NO_DEPENDENCY = "UNAVAILABLE_NO_DEPENDENCY"
    RENDER_FAILED = "RENDER_FAILED"


class DataQualitySeverity(StrEnum):
    """Severity of surfaced missing-evidence or incompatibility warnings."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
