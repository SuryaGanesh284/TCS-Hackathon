from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import API_V1_PREFIX, APP_TITLE, APP_VERSION
from app.database import init_db
from app.routers import assets, assistant, dashboard, forecast, inventory, planner, system
from app.schemas import APIError
from app.seed import seed_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_database(reset=False, seed=42)
    yield


app = FastAPI(
    title=APP_TITLE,
    version=APP_VERSION,
    description="API for ManuMind AI — AI-Based Spare Parts Demand and Maintenance Prioritization Planner (Simulated Prototype Data).",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(APIError)
async def api_error_handler(_request: Request, exc: APIError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "error_code": exc.error_code},
    )


app.include_router(system.router, prefix=API_V1_PREFIX)
app.include_router(dashboard.router, prefix=API_V1_PREFIX)
app.include_router(inventory.router, prefix=API_V1_PREFIX)
app.include_router(forecast.router, prefix=API_V1_PREFIX)
app.include_router(assets.router, prefix=API_V1_PREFIX)
app.include_router(planner.router, prefix=API_V1_PREFIX)
app.include_router(assistant.router, prefix=API_V1_PREFIX)
