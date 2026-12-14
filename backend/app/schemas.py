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
