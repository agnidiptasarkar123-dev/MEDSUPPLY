"""Module 04: Intelligent Procurement Planning & Replenishment Engine."""

from app.engine.procurement.constants import (
    CONSERVATION_TOLERANCE,
    DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS,
    DEFAULT_MINIMUM_FORECAST_CONFIDENCE,
    DEFAULT_SAFETY_STOCK_Z_SCORE,
    DEFAULT_TARGET_COVER_DAYS,
    MAX_PROCUREMENT_HORIZON_DAYS,
    MIN_POSITIVE_NEED,
    ORDER_ROUNDING_EPSILON,
)
from app.engine.procurement.demand import (
    calculate_lead_time_demand,
    calculate_target_cover_demand,
)
from app.engine.procurement.domain import (
    InboundClassificationResult,
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    OrderQuantityCalculation,
    PostArrivalExpiryRisk,
    ProcurementAction,
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    ProcurementNetworkSummary,
    ProcurementReasoningTrace,
    ProcurementSuggestion,
    ProcurementTraceCalculations,
    ProcurementTraceInbound,
    ProcurementTraceInputs,
    RejectedSupplierAlternative,
    ScenarioComparison,
    SupplierOption,
)
from app.engine.procurement.explanations import (
    build_deterministic_suggestion_id,
    build_procurement_reasoning_trace,
)
from app.engine.procurement.inbound import (
    classify_inbound_supply,
    to_confirmed_inbound_shipments,
)
from app.engine.procurement.inventory_position import (
    ArrivalInventoryProjection,
    project_stock_at_supplier_arrival,
)
from app.engine.procurement.order_quantity import (
    calculate_order_quantity,
    evaluate_post_arrival_expiry_risk,
)
from app.engine.procurement.recommendations import (
    classify_procurement_action,
    has_sufficient_forecast_confidence,
)
from app.engine.procurement.reorder import (
    calculate_inventory_position,
    calculate_reorder_point,
    is_reorder_triggered,
)
from app.engine.procurement.safety_stock import calculate_procurement_safety_stock
from app.engine.procurement.scenarios import (
    SingleScenarioOutcome,
    ThreeScenarioAnalysis,
    compute_procurement_scenarios,
)
from app.engine.procurement.service import (
    extract_proposals_for_facility_medicine,
    plan_facility_medicine_procurement,
    plan_network_procurement,
)
from app.engine.procurement.suppliers import rank_suppliers, select_primary_supplier
from app.engine.procurement.validation import (
    ProcurementInvariantError,
    ProcurementValidationError,
    validate_lead_time_days,
    validate_max_order_quantity,
    validate_moq,
    validate_order_multiple,
    validate_z_score,
)

__all__ = [
    "ArrivalInventoryProjection",
    "CONSERVATION_TOLERANCE",
    "DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS",
    "DEFAULT_MINIMUM_FORECAST_CONFIDENCE",
    "DEFAULT_SAFETY_STOCK_Z_SCORE",
    "DEFAULT_TARGET_COVER_DAYS",
    "InboundClassificationResult",
    "InboundShipment",
    "InboundSourceType",
    "InboundStatus",
    "MAX_PROCUREMENT_HORIZON_DAYS",
    "MIN_POSITIVE_NEED",
    "ORDER_ROUNDING_EPSILON",
    "OrderQuantityCalculation",
    "PostArrivalExpiryRisk",
    "ProcurementAction",
    "ProcurementConfig",
    "ProcurementFacilityMedicineInput",
    "ProcurementInvariantError",
    "ProcurementNetworkInput",
    "ProcurementNetworkSummary",
    "ProcurementReasoningTrace",
    "ProcurementSuggestion",
    "ProcurementTraceCalculations",
    "ProcurementTraceInbound",
    "ProcurementTraceInputs",
    "ProcurementValidationError",
    "RejectedSupplierAlternative",
    "ScenarioComparison",
    "SingleScenarioOutcome",
    "SupplierOption",
    "ThreeScenarioAnalysis",
    "build_deterministic_suggestion_id",
    "build_procurement_reasoning_trace",
    "calculate_inventory_position",
    "calculate_lead_time_demand",
    "calculate_order_quantity",
    "calculate_procurement_safety_stock",
    "calculate_reorder_point",
    "calculate_target_cover_demand",
    "classify_inbound_supply",
    "classify_procurement_action",
    "compute_procurement_scenarios",
    "evaluate_post_arrival_expiry_risk",
    "extract_proposals_for_facility_medicine",
    "has_sufficient_forecast_confidence",
    "is_reorder_triggered",
    "plan_facility_medicine_procurement",
    "plan_network_procurement",
    "project_stock_at_supplier_arrival",
    "rank_suppliers",
    "select_primary_supplier",
    "to_confirmed_inbound_shipments",
    "validate_lead_time_days",
    "validate_max_order_quantity",
    "validate_moq",
    "validate_order_multiple",
    "validate_z_score",
]
