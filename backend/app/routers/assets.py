from fastapi import APIRouter

from app.schemas import (
    AssessRiskRequest,
    AssessRiskResponse,
    AssetDetailResponse,
    AssetListResponse,
    AssetReadingsResponse,
    SensorReadingCreateRequest,
    SensorReadingOut,
    WorkOrderCreateRequest,
    WorkOrderListResponse,
    WorkOrderOut,
    WorkOrderUpdateRequest,
)
from app.services import assets as asset_service

router = APIRouter(tags=["Assets & Maintenance"])


@router.get("/assets", response_model=AssetListResponse)
def list_assets(
    search: str | None = None,
    status: str | None = None,
    criticality: str | None = None,
) -> AssetListResponse:
    return asset_service.list_assets(search=search, status=status, criticality=criticality)


@router.get("/assets/{asset_id}", response_model=AssetDetailResponse)
def get_asset(asset_id: str) -> AssetDetailResponse:
    return asset_service.get_asset_detail(asset_id)


@router.get("/assets/{asset_id}/readings", response_model=AssetReadingsResponse)
def get_asset_readings(asset_id: str, range: str = "30d") -> AssetReadingsResponse:
    return asset_service.get_asset_readings(asset_id, range_str=range)


@router.post("/assets/{asset_id}/readings", response_model=SensorReadingOut, status_code=201)
def add_asset_reading(asset_id: str, payload: SensorReadingCreateRequest) -> SensorReadingOut:
    return asset_service.add_asset_reading(asset_id, payload)


@router.post("/maintenance/assess-risk", response_model=AssessRiskResponse)
def assess_risk(payload: AssessRiskRequest | None = None) -> AssessRiskResponse:
    return asset_service.assess_risk(payload or AssessRiskRequest())


@router.get("/maintenance/work-orders", response_model=WorkOrderListResponse)
def list_work_orders(
    status: str | None = None,
    priority: str | None = None,
    asset_id: str | None = None,
) -> WorkOrderListResponse:
    return asset_service.list_work_orders(status=status, priority=priority, asset_id=asset_id)


@router.post("/maintenance/work-orders", response_model=WorkOrderOut, status_code=201)
def create_work_order(payload: WorkOrderCreateRequest) -> WorkOrderOut:
    return asset_service.create_work_order(payload)


@router.patch("/maintenance/work-orders/{work_order_id}", response_model=WorkOrderOut)
def update_work_order(work_order_id: str, payload: WorkOrderUpdateRequest) -> WorkOrderOut:
    return asset_service.update_work_order(work_order_id, payload)
