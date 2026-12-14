from fastapi import APIRouter, Query

from app.schemas import (
    MaintenancePrioritiesResponse,
    PlannerGenerateRequest,
    PlannerGenerateResponse,
    RecommendationDetailResponse,
    RecommendationListResponse,
    RecommendationStatusUpdate,
    SimulateScenarioRequest,
    SimulateScenarioResponse,
)
from app.services import planner as planner_service

router = APIRouter(tags=["Maintenance Priorities & Unified Planner"])


@router.get("/maintenance/priorities", response_model=MaintenancePrioritiesResponse)
def maintenance_priorities(
    limit: int = Query(10, ge=1, le=50),
    horizon_days: int = Query(30, ge=1, le=180),
) -> MaintenancePrioritiesResponse:
    return planner_service.get_maintenance_priorities(limit=limit, horizon_days=horizon_days)


@router.post("/planner/generate", response_model=PlannerGenerateResponse)
def generate_plan(payload: PlannerGenerateRequest | None = None) -> PlannerGenerateResponse:
    return planner_service.generate_unified_plan(payload or PlannerGenerateRequest())


@router.get("/planner/recommendations", response_model=RecommendationListResponse)
def list_recommendations(
    status: str | None = None,
    priority: str | None = None,
    limit: int = Query(20, ge=1, le=100),
) -> RecommendationListResponse:
    return planner_service.list_recommendations(status=status, priority=priority, limit=limit)


@router.get("/planner/recommendations/{recommendation_id}", response_model=RecommendationDetailResponse)
def get_recommendation(recommendation_id: str) -> RecommendationDetailResponse:
    return planner_service.get_recommendation_detail(recommendation_id)


@router.patch("/planner/recommendations/{recommendation_id}", response_model=RecommendationDetailResponse)
def update_recommendation(
    recommendation_id: str, payload: RecommendationStatusUpdate
) -> RecommendationDetailResponse:
    return planner_service.update_recommendation_status(recommendation_id, payload)


@router.post("/planner/simulate", response_model=SimulateScenarioResponse)
def simulate_scenario(payload: SimulateScenarioRequest) -> SimulateScenarioResponse:
    return planner_service.simulate_scenario(payload)
