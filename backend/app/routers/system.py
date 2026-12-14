from fastapi import APIRouter, File, Form, UploadFile

from app.config import APP_VERSION, SIMULATED_DATA_NOTICE
from app.database import db_session
from app.schemas import (
    DataImportResponse,
    DemoSeedRequest,
    DemoSeedResponse,
    DemoStatusResponse,
    HealthResponse,
)
from app.seed import get_record_counts, seed_database
from app.services.inventory import import_csv_data

router = APIRouter(tags=["System & Demo"])


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    return HealthResponse(
        status="ok",
        version=APP_VERSION,
        simulated_data_notice=SIMULATED_DATA_NOTICE,
    )


@router.post("/demo/seed", response_model=DemoSeedResponse)
def seed_demo(payload: DemoSeedRequest | None = None) -> DemoSeedResponse:
    req = payload or DemoSeedRequest()
    counts = seed_database(reset=req.reset, seed=req.seed)
    return DemoSeedResponse(
        message="Demo data ready (simulated manufacturing dataset)",
        parts=counts["spare_parts"],
        assets=counts["assets"],
        suppliers=counts["suppliers"],
        work_orders=counts["maintenance_work_orders"],
        is_simulated=True,
    )


@router.get("/demo/status", response_model=DemoStatusResponse)
def demo_status() -> DemoStatusResponse:
    with db_session() as conn:
        counts = get_record_counts(conn)
    seeded = counts["spare_parts"] > 0 and counts["assets"] > 0
    return DemoStatusResponse(
        seeded=seeded,
        is_simulated=True,
        record_counts=counts,
        notes=SIMULATED_DATA_NOTICE,
    )


@router.post("/data/import", response_model=DataImportResponse)
async def import_data(
    file: UploadFile = File(...),
    dataset_type: str = Form("spare_parts"),
) -> DataImportResponse:
    content = await file.read()
    return import_csv_data(content, dataset_type=dataset_type)
