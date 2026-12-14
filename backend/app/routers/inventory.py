from fastapi import APIRouter, Query

from app.schemas import (
    InventoryTransactionRequest,
    InventoryTransactionResponse,
    PartUsageResponse,
    ShortagesResponse,
    SparePartCreateRequest,
    SparePartDetailResponse,
    SparePartListResponse,
    SparePartUpdateRequest,
)
from app.services import inventory as inv_service

router = APIRouter(prefix="/inventory", tags=["Inventory"])


@router.get("/parts", response_model=SparePartListResponse)
def list_parts(
    search: str | None = None,
    category: str | None = None,
    stock_status: str | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
) -> SparePartListResponse:
    return inv_service.list_parts(
        search=search,
        category=category,
        stock_status=stock_status,
        skip=skip,
        limit=limit,
    )


@router.post("/parts", response_model=SparePartDetailResponse, status_code=201)
def create_part(payload: SparePartCreateRequest) -> SparePartDetailResponse:
    return inv_service.create_part(payload)


@router.get("/shortages", response_model=ShortagesResponse)
def get_shortages(horizon_days: int = Query(30, ge=1, le=365)) -> ShortagesResponse:
    return inv_service.get_shortages(horizon_days=horizon_days)


@router.get("/parts/{part_id}", response_model=SparePartDetailResponse)
def get_part(part_id: str) -> SparePartDetailResponse:
    return inv_service.get_part(part_id)


@router.patch("/parts/{part_id}", response_model=SparePartDetailResponse)
def update_part(part_id: str, payload: SparePartUpdateRequest) -> SparePartDetailResponse:
    return inv_service.update_part(part_id, payload)


@router.get("/parts/{part_id}/usage", response_model=PartUsageResponse)
def get_part_usage(part_id: str, range: str = "90d") -> PartUsageResponse:
    return inv_service.get_part_usage(part_id, range_str=range)


@router.post("/transactions", response_model=InventoryTransactionResponse, status_code=201)
def create_transaction(payload: InventoryTransactionRequest) -> InventoryTransactionResponse:
    return inv_service.record_transaction(payload)
