from fastapi import APIRouter, Query

from app.schemas import (
    ForecastAccuracyResponse,
    ForecastDemandRequest,
    ForecastDemandResponse,
    PartForecastSummary,
    ReorderRecommendationsResponse,
    ReorderRequest,
)
from app.services import forecasting as fc_service

router = APIRouter(prefix="/forecast", tags=["Forecasting & Reorder"])


@router.post("/demand", response_model=ForecastDemandResponse)
def forecast_demand(payload: ForecastDemandRequest | None = None) -> ForecastDemandResponse:
    return fc_service.generate_demand_forecasts(payload or ForecastDemandRequest())


@router.get("/demand/{part_id}", response_model=PartForecastSummary)
def get_part_forecast(part_id: str) -> PartForecastSummary:
    return fc_service.get_saved_forecast(part_id)


@router.post("/reorder-recommendations", response_model=ReorderRecommendationsResponse)
def reorder_recommendations(payload: ReorderRequest | None = None) -> ReorderRecommendationsResponse:
    return fc_service.compute_reorder_recommendations(payload or ReorderRequest())


@router.get("/accuracy", response_model=ForecastAccuracyResponse)
def forecast_accuracy(
    part_id: str | None = None,
    evaluation_window_days: int = Query(30, ge=7, le=45),
) -> ForecastAccuracyResponse:
    return fc_service.evaluate_forecast_accuracy(
        part_id=part_id,
        evaluation_window_days=evaluation_window_days,
    )
