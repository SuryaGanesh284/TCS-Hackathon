from typing import Any, Optional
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
