from datetime import datetime, timedelta, timezone
from pathlib import Path
import random

from app.config import DB_PATH
from app.database import db_session, init_db


def _iso_date(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d")


def _iso_ts(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def seed_database(reset: bool = True, seed: int = 42, db_path: Path | str = DB_PATH) -> dict[str, int]:
    """Populate SQLite with deterministic simulated manufacturing data."""
    init_db(db_path)
    rng = random.Random(seed)
    now = datetime.now(timezone.utc).replace(hour=9, minute=0, second=0, microsecond=0)

    with db_session(db_path) as conn:
        if not reset:
            existing_parts = conn.execute("SELECT COUNT(*) FROM spare_parts").fetchone()[0]
            if existing_parts > 0:
                return get_record_counts(conn)

        # Clear tables in FK-safe order
        for table in [
            "recommendations",
            "forecast_snapshots",
            "inventory_transactions",
            "maintenance_work_orders",
            "sensor_readings",
            "consumption_history",
            "asset_part_requirements",
            "spare_parts",
            "assets",
            "suppliers",
        ]:
            conn.execute(f"DELETE FROM {table}")

        suppliers = [
            ("SUP-001", "Apex Precision Bearings", 12, 0.92),
            ("SUP-002", "VoltDrive Industrial", 7, 0.96),
            ("SUP-003", "HydroFlow Components", 10, 0.89),
            ("SUP-004", "Pneumatic & Seal Co", 5, 0.97),
        ]
        conn.executemany(
            "INSERT INTO suppliers (supplier_id, name, lead_time_days, reliability_score) VALUES (?, ?, ?, ?)",
            suppliers,
        )

        # 20 spare parts; SP-001 matches Section 12 demo scenario (stock=2, lead_time=12)
        spare_parts = [
            ("SP-001", "Industrial Bearing", "Mechanical", 850.0, 2, 4, 12, "SUP-001", "HIGH"),
            ("SP-002", "Servo Motor Encoder", "Electrical", 1420.0, 2, 3, 7, "SUP-002", "HIGH"),
            ("SP-003", "Hydraulic Seal Kit", "Hydraulic", 310.0, 3, 5, 10, "SUP-003", "HIGH"),
            ("SP-004", "Coolant Pump Impeller", "Mechanical", 520.0, 4, 3, 12, "SUP-001", "MEDIUM"),
            ("SP-005", "Proximity Inductive Sensor", "Electrical", 145.0, 6, 4, 7, "SUP-002", "MEDIUM"),
            ("SP-006", "High-Pressure Hose Assembly", "Hydraulic", 275.0, 3, 4, 10, "SUP-003", "HIGH"),
            ("SP-007", "Drive Timing Belt", "Mechanical", 190.0, 8, 4, 12, "SUP-001", "MEDIUM"),
            ("SP-008", "Pneumatic Solenoid Valve", "Pneumatic", 225.0, 5, 3, 5, "SUP-004", "MEDIUM"),
            ("SP-009", "Spindle Cooling Fan", "Electrical", 340.0, 3, 3, 7, "SUP-002", "MEDIUM"),
            ("SP-010", "Linear Guide Carriage", "Mechanical", 980.0, 2, 2, 12, "SUP-001", "HIGH"),
            ("SP-011", "Hydraulic Proportional Valve", "Hydraulic", 1150.0, 2, 2, 10, "SUP-003", "HIGH"),
            ("SP-012", "PLC Relay Module", "Electrical", 210.0, 7, 4, 7, "SUP-002", "MEDIUM"),
            ("SP-013", "Air Compressor Intake Filter", "Pneumatic", 95.0, 10, 4, 5, "SUP-004", "LOW"),
            ("SP-014", "Conveyor Roller Bearing", "Mechanical", 160.0, 9, 5, 12, "SUP-001", "MEDIUM"),
            ("SP-015", "Welding Torch Nozzle Pack", "Mechanical", 125.0, 12, 6, 5, "SUP-004", "MEDIUM"),
            ("SP-016", "Thermal Overload Relay", "Electrical", 180.0, 6, 3, 7, "SUP-002", "MEDIUM"),
            ("SP-017", "Pressure Relief Cartridge", "Hydraulic", 430.0, 4, 3, 10, "SUP-003", "HIGH"),
            # Low-priority slow-moving / overstocked items to show carrying-cost optimization
            ("SP-018", "Cabinet Air Filter", "Pneumatic", 45.0, 42, 6, 5, "SUP-004", "LOW"),
            ("SP-019", "Panel Indicator Lamp Pack", "Electrical", 32.0, 55, 8, 7, "SUP-002", "LOW"),
            ("SP-020", "Standard Brass Fitting Set", "Pneumatic", 28.0, 64, 10, 5, "SUP-004", "LOW"),
        ]
        conn.executemany(
            """
            INSERT INTO spare_parts
            (part_id, name, category, unit_cost, stock_qty, safety_stock, lead_time_days, supplier_id, criticality)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            spare_parts,
        )

        # 10 assets; AST-001 matches Section 12 CNC Machine 01
        assets = [
            ("AST-001", "CNC Machine 01", "Plant-A", "HIGH", "RUNNING", "2022-03-15", 4200),
            ("AST-002", "Hydraulic Press 02", "Plant-A", "HIGH", "RUNNING", "2021-07-10", 5180),
            ("AST-003", "Injection Molder 03", "Plant-A", "HIGH", "RUNNING", "2023-01-20", 3120),
            ("AST-004", "Robotic Welder 01", "Plant-B", "HIGH", "RUNNING", "2022-09-05", 3890),
            ("AST-005", "Air Compressor Unit B", "Plant-A", "MEDIUM", "RUNNING", "2020-11-12", 6420),
            ("AST-006", "Packaging Conveyor Line 2", "Plant-B", "MEDIUM", "RUNNING", "2021-04-18", 4750),
            ("AST-007", "Laser Cutter 01", "Plant-B", "HIGH", "MAINTENANCE_DUE", "2022-06-22", 4010),
            ("AST-008", "Stamping Press 04", "Plant-A", "MEDIUM", "RUNNING", "2021-10-01", 4980),
            ("AST-009", "Automated Palletizer", "Plant-B", "LOW", "RUNNING", "2023-05-11", 2150),
            ("AST-010", "Process Chiller 01", "Plant-A", "MEDIUM", "RUNNING", "2020-08-30", 6910),
        ]
        conn.executemany(
            """
            INSERT INTO assets
            (asset_id, name, site, production_criticality, status, installation_date, operating_hours)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            assets,
        )

        # Asset-to-part mappings (AST-001 requires 4x SP-001)
        asset_parts = [
            ("AST-001", "SP-001", 4),
            ("AST-001", "SP-002", 1),
            ("AST-001", "SP-004", 1),
            ("AST-002", "SP-003", 2),
            ("AST-002", "SP-006", 2),
            ("AST-002", "SP-011", 1),
            ("AST-003", "SP-003", 2),
            ("AST-003", "SP-017", 1),
            ("AST-003", "SP-005", 2),
            ("AST-004", "SP-015", 3),
            ("AST-004", "SP-002", 1),
            ("AST-004", "SP-012", 1),
            ("AST-005", "SP-013", 2),
            ("AST-005", "SP-008", 2),
            ("AST-006", "SP-014", 4),
            ("AST-006", "SP-007", 2),
            ("AST-007", "SP-010", 2),
            ("AST-007", "SP-009", 2),
            ("AST-008", "SP-001", 2),
            ("AST-008", "SP-007", 1),
            ("AST-009", "SP-014", 2),
            ("AST-009", "SP-018", 1),
            ("AST-010", "SP-004", 1),
            ("AST-010", "SP-016", 1),
        ]
        conn.executemany(
            "INSERT INTO asset_part_requirements (asset_id, part_id, quantity_per_maintenance) VALUES (?, ?, ?)",
            asset_parts,
        )

        # 90 days of consumption history for realistic forecasting & back-testing
        consumption_rows = []
        part_asset_lookup: dict[str, list[str]] = {}
        for asset_id, part_id, _ in asset_parts:
            part_asset_lookup.setdefault(part_id, []).append(asset_id)

        daily_rates = {
            "SP-001": 0.45,
            "SP-002": 0.25,
            "SP-003": 0.38,
            "SP-004": 0.22,
            "SP-005": 0.30,
            "SP-006": 0.32,
            "SP-007": 0.28,
            "SP-008": 0.25,
            "SP-009": 0.20,
            "SP-010": 0.18,
            "SP-011": 0.16,
            "SP-012": 0.22,
            "SP-013": 0.35,
            "SP-014": 0.40,
            "SP-015": 0.55,
            "SP-016": 0.18,
            "SP-017": 0.20,
            "SP-018": 0.05,
            "SP-019": 0.04,
            "SP-020": 0.05,
        }

        for part in spare_parts:
            part_id = part[0]
            base_rate = daily_rates[part_id]
            linked_assets = part_asset_lookup.get(part_id, [None])
            for days_ago in range(89, -1, -1):
                day_dt = now - timedelta(days=days_ago)
                # Slight upward demand drift on critical bearing/seal parts
                trend = 1.0 + (0.35 * (89 - days_ago) / 89.0 if part_id in ("SP-001", "SP-003", "SP-006") else 0.0)
                weekday_factor = 1.15 if day_dt.weekday() < 5 else 0.55
                prob = min(0.95, base_rate * trend * weekday_factor)
                if rng.random() < prob:
                    qty = 1 if rng.random() < 0.72 else 2
                    if part_id == "SP-001" and days_ago in (14, 42):
                        qty = 3
                    asset_choice = rng.choice(linked_assets)
                    consumption_rows.append((part_id, _iso_ts(day_dt), qty, asset_choice))

        conn.executemany(
            "INSERT INTO consumption_history (part_id, consumed_at, quantity, asset_id) VALUES (?, ?, ?, ?)",
            consumption_rows,
        )

        # 30 days of sensor readings per asset
        sensor_rows = []
        for asset in assets:
            asset_id = asset[0]
            for days_ago in range(29, -1, -1):
                ts = _iso_ts(now - timedelta(days=days_ago))
                progress = (29 - days_ago) / 29.0
                if asset_id == "AST-001":
                    # CNC Machine 01: clear escalation in temperature and vibration
                    temp = 68.0 + 18.5 * (progress ** 1.4) + rng.uniform(-0.8, 0.8)
                    vib = 3.2 + 4.2 * (progress ** 1.5) + rng.uniform(-0.15, 0.15)
                    if days_ago == 0:
                        temp = 86.5
                        vib = 7.4
                    pressure = 6.8 + rng.uniform(-0.2, 0.2)
                elif asset_id == "AST-002":
                    # Hydraulic Press 02: moderately elevated pressure/temp/vibration
                    temp = 70.0 + 9.5 * progress + rng.uniform(-0.9, 0.9)
                    vib = 3.6 + 2.1 * progress + rng.uniform(-0.15, 0.15)
                    pressure = 185.0 + 12.0 * progress + rng.uniform(-2.0, 2.0)
                elif asset_id == "AST-007":
                    temp = 66.0 + 8.0 * progress + rng.uniform(-0.8, 0.8)
                    vib = 3.0 + 1.8 * progress + rng.uniform(-0.15, 0.15)
                    pressure = 5.4 + rng.uniform(-0.2, 0.2)
                else:
                    temp = 58.0 + rng.uniform(-3.0, 6.0)
                    vib = 2.1 + rng.uniform(-0.4, 1.1)
                    pressure = 6.0 + rng.uniform(-0.5, 0.5)

                sensor_rows.append(
                    (asset_id, ts, round(temp, 2), round(vib, 2), round(pressure, 2))
                )

        conn.executemany(
            """
            INSERT INTO sensor_readings (asset_id, recorded_at, temperature_c, vibration_mm_s, pressure)
            VALUES (?, ?, ?, ?, ?)
            """,
            sensor_rows,
        )

        # Maintenance work orders
        work_orders = [
            ("WO-001", "AST-001", "Inspect bearing assembly & spindle housing", "HIGH", "OPEN", _iso_date(now + timedelta(days=3)), None),
            ("WO-002", "AST-002", "Replace hydraulic cylinder seals & inspect hoses", "HIGH", "OPEN", _iso_date(now + timedelta(days=5)), None),
            ("WO-003", "AST-007", "Linear guide alignment & cooling fan check", "HIGH", "SCHEDULED", _iso_date(now + timedelta(days=6)), None),
            ("WO-004", "AST-003", "Calibrate proximity sensors & relief valve", "MEDIUM", "OPEN", _iso_date(now + timedelta(days=9)), None),
            ("WO-005", "AST-004", "Torch nozzle swap & servo encoder check", "MEDIUM", "OPEN", _iso_date(now + timedelta(days=11)), None),
            ("WO-006", "AST-006", "Conveyor roller bearing lubrication & belt check", "LOW", "OPEN", _iso_date(now + timedelta(days=14)), None),
            ("WO-007", "AST-001", "Routine spindle thermal check", "MEDIUM", "COMPLETED", _iso_date(now - timedelta(days=18)), _iso_ts(now - timedelta(days=18))),
            ("WO-008", "AST-005", "Intake filter & solenoid inspection", "LOW", "COMPLETED", _iso_date(now - timedelta(days=10)), _iso_ts(now - timedelta(days=10))),
        ]
        conn.executemany(
            """
            INSERT INTO maintenance_work_orders
            (work_order_id, asset_id, description, priority, status, due_date, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            work_orders,
        )

        return get_record_counts(conn)


def get_record_counts(conn) -> dict[str, int]:
    tables = [
        "suppliers",
        "spare_parts",
        "assets",
        "asset_part_requirements",
        "consumption_history",
        "sensor_readings",
        "maintenance_work_orders",
        "recommendations",
    ]
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
