from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class APIError(Exception):
    """Domain exception serialized as consistent JSON {detail, error_code}."""

    def __init__(self, status_code: int, detail: str, error_code: str) -> None:
        self.status_code = status_code
        self.detail = detail
        self.error_code = error_code
        super().__init__(detail)


class ErrorResponse(BaseModel):
    detail: str
    error_code: str


class HealthResponse(BaseModel):
    status: str
    version: str
    simulated_data_notice: str


class DemoSeedRequest(BaseModel):
    reset: bool = True
    seed: int = 42


class DemoSeedResponse(BaseModel):
    message: str
    parts: int
    assets: int
    suppliers: int
    work_orders: int
    is_simulated: bool = True


class DemoStatusResponse(BaseModel):
    seeded: bool
    is_simulated: bool = True
    record_counts: dict[str, int]
    notes: str
    extra: Optional[dict[str, Any]] = None


class SparePartOut(BaseModel):
    part_id: str
    name: str
    category: str
    unit_cost: float
    stock_qty: int
    safety_stock: int
    lead_time_days: int
    supplier_id: str
    supplier_name: Optional[str] = None
    criticality: str
    stock_status: str
    avg_daily_usage: float = 0.0
    days_of_cover: Optional[float] = None


class SparePartListResponse(BaseModel):
    items: list[SparePartOut]
    total: int
    is_simulated: bool = True


class SparePartDetailResponse(BaseModel):
    part: SparePartOut
    stock_status: str
    linked_assets: list[dict[str, Any]]
    is_simulated: bool = True


class SparePartCreateRequest(BaseModel):
    part_id: str = Field(..., min_length=2)
    name: str = Field(..., min_length=2)
    category: str = "Mechanical"
    unit_cost: float = Field(100.0, ge=0)
    stock_qty: int = Field(0, ge=0)
    safety_stock: int = Field(2, ge=0)
    lead_time_days: int = Field(7, ge=1)
    supplier_id: str = "SUP-001"
    criticality: Literal["HIGH", "MEDIUM", "LOW"] = "MEDIUM"


class SparePartUpdateRequest(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    unit_cost: Optional[float] = Field(default=None, ge=0)
    stock_qty: Optional[int] = Field(default=None, ge=0)
    safety_stock: Optional[int] = Field(default=None, ge=0)
    lead_time_days: Optional[int] = Field(default=None, ge=1)
    supplier_id: Optional[str] = None
    criticality: Optional[Literal["HIGH", "MEDIUM", "LOW"]] = None


class UsagePoint(BaseModel):
    date: str
    quantity: int


class PartUsageResponse(BaseModel):
    part_id: str
    part_name: str
    range: str
    total_consumed: int
    avg_daily_usage: float
    usage: list[UsagePoint]
    is_simulated: bool = True


class ShortageItem(BaseModel):
    part_id: str
    name: str
    category: str
    criticality: str
    available: int
    safety_stock: int
    expected_demand: int
    planned_maintenance_demand: int
    shortage_qty: int
    lead_time_days: int
    supplier_id: str
    affected_assets: list[str]
    severity: str


class ShortagesResponse(BaseModel):
    horizon_days: int
    shortages: list[ShortageItem]
    total: int
    is_simulated: bool = True


class InventoryTransactionRequest(BaseModel):
    part_id: str
    transaction_type: Literal["RECEIPT", "ISSUE", "ADJUSTMENT"]
    quantity: int
    reference: Optional[str] = None


class InventoryTransactionResponse(BaseModel):
    transaction_id: str
    part_id: str
    transaction_type: str
    quantity: int
    stock_after: int
    reference: Optional[str] = None
    created_at: str


class DataImportResponse(BaseModel):
    dataset_type: str
    imported: int
    deduplicated: int
    rejected: int
    errors: list[str]


class DashboardSummaryResponse(BaseModel):
    total_parts: int
    low_stock: int
    overstocked_parts: int
    critical_assets: int
    open_work_orders: int
    inventory_value: float
    is_simulated: bool = True


class DashboardAlert(BaseModel):
    alert_id: str
    type: str
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    title: str
    message: str
    entity_type: str
    entity_id: str


class DashboardAlertsResponse(BaseModel):
    alerts: list[DashboardAlert]
    total: int
    is_simulated: bool = True


class TrendPoint(BaseModel):
    date: str
    value: float


class DashboardTrendsResponse(BaseModel):
    metric: str
    range: str
    series: list[TrendPoint]
    is_simulated: bool = True


class ForecastDemandRequest(BaseModel):
    part_ids: Optional[list[str]] = None
    horizon_days: int = Field(30, ge=1, le=180)
    method: Literal["auto", "ewma", "moving_average", "ridge_trend"] = "auto"


class ForecastPoint(BaseModel):
    date: str
    quantity: float
    moving_average: Optional[float] = None
    ridge_trend: Optional[float] = None


class PartForecastSummary(BaseModel):
    part_id: str
    part_name: str
    horizon_days: int
    predicted_demand: float
    avg_daily_forecast: float
    method: str
    predictions: list[ForecastPoint]
    is_simulated: bool = True
    note: str = "Estimated demand based on simulated historical usage."


class ForecastDemandResponse(BaseModel):
    forecasts: list[PartForecastSummary]
    is_simulated: bool = True


class ReorderRequest(BaseModel):
    horizon_days: int = Field(30, ge=1, le=180)
    service_level: float = Field(0.95, ge=0.80, le=0.995)


class ReorderRecommendationItem(BaseModel):
    part_id: str
    part_name: str
    category: str
    criticality: str
    current_stock: int
    safety_stock: int
    lead_time_days: int
    avg_daily_demand: float
    expected_lead_time_demand: float
    planned_maintenance_demand: int
    reorder_point: int
    suggested_order_qty: int
    estimated_order_cost: float
    recommended_order_by: str
    urgency: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    reason: str


class ReorderRecommendationsResponse(BaseModel):
    horizon_days: int
    service_level: float
    recommendations: list[ReorderRecommendationItem]
    total_estimated_cost: float
    is_simulated: bool = True


class PartAccuracyMetric(BaseModel):
    part_id: str
    part_name: str
    mae: float
    mape: float
    actual_total: float
    predicted_total: float


class ForecastAccuracyResponse(BaseModel):
    mae: float
    mape: float
    evaluation_window_days: int
    method: str
    parts_evaluated: int
    per_part_metrics: list[PartAccuracyMetric]
    is_simulated: bool = True
    note: str = "Chronological walk-forward back-test on simulated daily consumption."


class SensorReadingOut(BaseModel):
    reading_id: str
    asset_id: str
    recorded_at: str
    temperature_c: float
    vibration_mm_s: float
    pressure: Optional[float] = None


class SensorReadingCreateRequest(BaseModel):
    temperature_c: float = Field(..., ge=-20, le=300)
    vibration_mm_s: float = Field(..., ge=0, le=100)
    pressure: Optional[float] = Field(default=None, ge=0)
    recorded_at: Optional[str] = None


class AssetReadingsResponse(BaseModel):
    asset_id: str
    asset_name: str
    range: str
    readings: list[SensorReadingOut]
    is_simulated: bool = True


class RiskFactorOut(BaseModel):
    name: str
    observed: Any
    threshold: str
    weight: float
    contribution: float
    impact: Literal["HIGH", "MEDIUM", "LOW"]


class AssetRiskAssessment(BaseModel):
    asset_id: str
    asset_name: str
    production_criticality: str
    risk_score: float
    risk_level: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    factors: list[RiskFactorOut]
    disclaimer: str
    is_simulated: bool = True


class RiskWeights(BaseModel):
    vibration: float = Field(0.35, ge=0, le=1)
    temperature: float = Field(0.25, ge=0, le=1)
    work_orders: float = Field(0.20, ge=0, le=1)
    criticality_hours: float = Field(0.20, ge=0, le=1)


class AssessRiskRequest(BaseModel):
    asset_ids: Optional[list[str]] = None
    weights: Optional[RiskWeights] = None


class AssessRiskResponse(BaseModel):
    assessments: list[AssetRiskAssessment]
    weights_used: dict[str, float]
    disclaimer: str
    is_simulated: bool = True


class AssetSummaryOut(BaseModel):
    asset_id: str
    name: str
    site: str
    production_criticality: str
    status: str
    installation_date: str
    operating_hours: int
    latest_temperature_c: Optional[float] = None
    latest_vibration_mm_s: Optional[float] = None
    risk_score: float
    risk_level: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    open_work_orders: int


class AssetListResponse(BaseModel):
    items: list[AssetSummaryOut]
    total: int
    is_simulated: bool = True


class WorkOrderOut(BaseModel):
    work_order_id: str
    asset_id: str
    asset_name: Optional[str] = None
    production_criticality: Optional[str] = None
    description: str
    priority: str
    status: str
    due_date: str
    completed_at: Optional[str] = None


class WorkOrderListResponse(BaseModel):
    items: list[WorkOrderOut]
    total: int
    is_simulated: bool = True


class WorkOrderCreateRequest(BaseModel):
    asset_id: str
    description: str = Field(..., min_length=3)
    priority: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"] = "HIGH"
    due_date: str


class WorkOrderUpdateRequest(BaseModel):
    status: Optional[Literal["OPEN", "SCHEDULED", "IN_PROGRESS", "COMPLETED"]] = None
    priority: Optional[Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]] = None
    due_date: Optional[str] = None
    description: Optional[str] = None


class AssetDetailResponse(BaseModel):
    asset: AssetSummaryOut
    latest_readings: Optional[SensorReadingOut] = None
    risk_assessment: AssetRiskAssessment
    required_parts: list[dict[str, Any]]
    work_orders: list[WorkOrderOut]
    is_simulated: bool = True


class MaintenancePriorityItem(BaseModel):
    rank: int
    asset_id: str
    asset_name: str
    site: str
    production_criticality: str
    risk_score: float
    priority_score: float
    priority: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    parts_ready: bool
    missing_parts_count: int
    earliest_due_date: Optional[str] = None
    reasons: list[str]


class MaintenancePrioritiesResponse(BaseModel):
    priorities: list[MaintenancePriorityItem]
    total: int
    disclaimer: str
    is_simulated: bool = True


class PlannerGenerateRequest(BaseModel):
    planning_horizon_days: int = Field(30, ge=1, le=180)
    resource_limit: int = Field(5, ge=1, le=20)


class PlannerPartRequirement(BaseModel):
    part_id: str
    part_name: str
    required_qty: int
    available_qty: int
    shortage_qty: int
    lead_time_days: int


class PlannerProcurementAction(BaseModel):
    part_id: str
    part_name: str
    order_qty: int
    recommended_total_order_qty: int
    lead_time_days: int
    supplier_id: str
    supplier_name: str
    estimated_cost: float


class PlannerActionItem(BaseModel):
    recommendation_id: str
    rank: int
    asset_id: str
    asset_name: str
    priority: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    risk_score: float
    priority_score: float
    recommended_action: str
    parts_ready: bool
    required_parts: list[PlannerPartRequirement]
    procurement_actions: list[PlannerProcurementAction]
    explanation: str
    reasoning: list[str]
    status: str = "PENDING"


class PlannerGenerateResponse(BaseModel):
    plan_id: str
    created_at: str
    planning_horizon_days: int
    resource_limit: int
    actions: list[PlannerActionItem]
    disclaimer: str
    is_simulated: bool = True


class RecommendationListResponse(BaseModel):
    recommendations: list[PlannerActionItem]
    total: int
    is_simulated: bool = True


class RecommendationDetailResponse(BaseModel):
    recommendation: PlannerActionItem
    reasoning: list[str]
    is_simulated: bool = True


class RecommendationStatusUpdate(BaseModel):
    status: Literal["PENDING", "APPROVED", "ORDERED", "COMPLETED"]


class SimulateScenarioRequest(BaseModel):
    part_id: str
    extra_lead_time_days: int = Field(0, ge=-10, le=90)
    stock_change: int = Field(0, ge=-100, le=500)
    horizon_days: int = Field(30, ge=1, le=180)


class SimulationSnapshot(BaseModel):
    stock_qty: int
    lead_time_days: int
    expected_lead_time_demand: float
    expected_horizon_demand: float
    shortage: bool
    shortage_qty: int
    days_of_cover: Optional[float] = None


class SimulateScenarioResponse(BaseModel):
    part_id: str
    part_name: str
    baseline: SimulationSnapshot
    scenario: SimulationSnapshot
    affected_assets: list[str]
    impact: str
    is_simulated: bool = True


class AssistantQueryRequest(BaseModel):
    question: str = Field(..., min_length=2)


class AssistantQueryResponse(BaseModel):
    question: str
    answer: str
    supporting_data: list[dict[str, Any]]
    source: str
    is_simulated: bool = True


class AssistantSuggestionsResponse(BaseModel):
    suggestions: list[str]


def parse_range_days(range_str: str, default: int = 30) -> int:
    s = (range_str or "").strip().lower()
    if s.endswith("d") and s[:-1].isdigit():
        return max(1, min(365, int(s[:-1])))
    if s.isdigit():
        return max(1, min(365, int(s)))
    return default


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def utc_cutoff_date(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
