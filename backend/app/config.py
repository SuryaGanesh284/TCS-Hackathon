from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "manumind.db"

API_V1_PREFIX = "/api/v1"
APP_TITLE = "ManuMind AI API"
APP_VERSION = "1.0"

RISK_WEIGHTS = {
    "vibration": 0.35,
    "temperature": 0.25,
    "work_orders": 0.20,
    "criticality_hours": 0.20,
}

RISK_THRESHOLDS = {
    "vibration_safe_mm_s": 4.5,
    "vibration_critical_mm_s": 8.0,
    "temperature_safe_c": 75.0,
    "temperature_critical_c": 95.0,
}

RISK_DISCLAIMER = "Prototype risk score; not a certified failure probability."
SIMULATED_DATA_NOTICE = "Simulated demo data generated for prototype evaluation."
