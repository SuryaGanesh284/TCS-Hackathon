from fastapi import APIRouter, Query

from app.schemas import DashboardAlertsResponse, DashboardSummaryResponse, DashboardTrendsResponse
from app.services import dashboard as dash_service

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def dashboard_summary(site_id: str | None = None) -> DashboardSummaryResponse:
    return dash_service.get_dashboard_summary(site_id=site_id)


@router.get("/alerts", response_model=DashboardAlertsResponse)
def dashboard_alerts(
    severity: str | None = None,
    limit: int = Query(20, ge=1, le=100),
) -> DashboardAlertsResponse:
    return dash_service.get_dashboard_alerts(severity=severity, limit=limit)


@router.get("/trends", response_model=DashboardTrendsResponse)
def dashboard_trends(
    metric: str = "demand",
    range: str = "30d",
) -> DashboardTrendsResponse:
    return dash_service.get_dashboard_trends(metric=metric, range_str=range)
