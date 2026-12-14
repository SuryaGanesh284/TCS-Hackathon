import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import DB_PATH


def get_connection(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: Path | str = DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    lead_time_days INTEGER NOT NULL,
    reliability_score REAL
);

CREATE TABLE IF NOT EXISTS spare_parts (
    part_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_cost REAL NOT NULL,
    stock_qty INTEGER NOT NULL,
    safety_stock INTEGER NOT NULL,
    lead_time_days INTEGER NOT NULL,
    supplier_id TEXT NOT NULL,
    criticality TEXT NOT NULL,
    FOREIGN KEY (supplier_id) REFERENCES suppliers(supplier_id)
);

CREATE TABLE IF NOT EXISTS assets (
    asset_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    site TEXT NOT NULL,
    production_criticality TEXT NOT NULL,
    status TEXT NOT NULL,
    installation_date TEXT NOT NULL,
    operating_hours INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_part_requirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL,
    part_id TEXT NOT NULL,
    quantity_per_maintenance INTEGER NOT NULL,
    FOREIGN KEY (asset_id) REFERENCES assets(asset_id),
    FOREIGN KEY (part_id) REFERENCES spare_parts(part_id),
    UNIQUE (asset_id, part_id)
);

CREATE TABLE IF NOT EXISTS consumption_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id TEXT NOT NULL,
    consumed_at TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    asset_id TEXT,
    FOREIGN KEY (part_id) REFERENCES spare_parts(part_id),
    FOREIGN KEY (asset_id) REFERENCES assets(asset_id)
);

CREATE TABLE IF NOT EXISTS sensor_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    temperature_c REAL NOT NULL,
    vibration_mm_s REAL NOT NULL,
    pressure REAL,
    FOREIGN KEY (asset_id) REFERENCES assets(asset_id)
);

CREATE TABLE IF NOT EXISTS maintenance_work_orders (
    work_order_id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL,
    description TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL,
    due_date TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY (asset_id) REFERENCES assets(asset_id)
);

CREATE TABLE IF NOT EXISTS recommendations (
    recommendation_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    part_id TEXT,
    type TEXT NOT NULL,
    priority TEXT NOT NULL,
    explanation TEXT NOT NULL,
    status TEXT NOT NULL,
    plan_id TEXT,
    payload_json TEXT,
    FOREIGN KEY (asset_id) REFERENCES assets(asset_id),
    FOREIGN KEY (part_id) REFERENCES spare_parts(part_id)
);

CREATE TABLE IF NOT EXISTS inventory_transactions (
    transaction_id TEXT PRIMARY KEY,
    part_id TEXT NOT NULL,
    transaction_type TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    stock_after INTEGER NOT NULL,
    reference TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (part_id) REFERENCES spare_parts(part_id)
);

CREATE TABLE IF NOT EXISTS forecast_snapshots (
    part_id TEXT PRIMARY KEY,
    horizon_days INTEGER NOT NULL,
    method TEXT NOT NULL,
    predicted_demand REAL NOT NULL,
    predictions_json TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    FOREIGN KEY (part_id) REFERENCES spare_parts(part_id)
);
"""


def init_db(db_path: Path | str = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
