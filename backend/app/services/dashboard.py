from datetime import datetime, timedelta, timezone

from app.config import RISK_THRESHOLDS
from app.database import db_session
from app.schemas import (
    DashboardAlert,
    DashboardAlertsResponse,
    DashboardSummaryResponse,
    DashboardTrendsResponse,
    TrendPoint,
    parse_range_days,
)
from app.services.inventory import compute_stock_status, get_shortages


def get_dashboard_summary(site_id: str | None = None) -> DashboardSummaryResponse:
    with db_session() as conn:
        parts = conn.execute("SELECT part_id, stock_qty, safety_stock, unit_cost FROM spare_parts").fetchall()
        total_parts = len(parts)
        low_stock = sum(1 for p in parts if int(p["stock_qty"]) <= int(p["safety_stock"]))
        inventory_value = round(sum(int(p["stock_qty"]) * float(p["unit_cost"]) for p in parts), 2)

        usage_rows = conn.execute(
            "SELECT part_id, SUM(quantity) AS qty FROM consumption_history GROUP BY part_id"
        ).fetchall()
        usage_map = {r["part_id"]: float(r["qty"]) / 90.0 for r in usage_rows}
        overstocked = sum(
            1
            for p in parts
            if compute_stock_status(p["stock_qty"], p["safety_stock"], usage_map.get(p["part_id"], 0.0)) == "OVERSTOCK"
        )

        if site_id:
            asset_rows = conn.execute(
                "SELECT asset_id, production_criticality FROM assets WHERE site = ?", (site_id,)
            ).fetchall()
            open_wo = conn.execute(
                """
                SELECT COUNT(*) FROM maintenance_work_orders wo
                JOIN assets a ON a.asset_id = wo.asset_id
                WHERE a.site = ? AND wo.status IN ('OPEN', 'SCHEDULED', 'IN_PROGRESS')
                """,
                (site_id,),
            ).fetchone()[0]
        else:
            asset_rows = conn.execute("SELECT asset_id, production_criticality FROM assets").fetchall()
            open_wo = conn.execute(
                "SELECT COUNT(*) FROM maintenance_work_orders WHERE status IN ('OPEN', 'SCHEDULED', 'IN_PROGRESS')"
            ).fetchone()[0]

        critical_assets = sum(1 for a in asset_rows if a["production_criticality"] == "HIGH")

    return DashboardSummaryResponse(
        total_parts=total_parts,
        low_stock=low_stock,
        overstocked_parts=overstocked,
        critical_assets=critical_assets,
        open_work_orders=int(open_wo),
        inventory_value=inventory_value,
    )


def get_dashboard_alerts(severity: str | None = None, limit: int = 20) -> DashboardAlertsResponse:
    alerts: list[DashboardAlert] = []
    shortages_resp = get_shortages(horizon_days=30)

    for s in shortages_resp.shortages:
        alerts.append(
            DashboardAlert(
                alert_id=f"ALT-STK-{s.part_id}",
                type="LOW_STOCK",
                severity="CRITICAL" if s.severity == "CRITICAL" else "HIGH",
                title=f"Spare part shortage risk: {s.name} ({s.part_id})",
                message=(
                    f"{s.available} in stock vs {s.expected_demand} expected demand "
                    f"(safety stock {s.safety_stock}, {s.lead_time_days}d lead time)."
                ),
                entity_type="spare_part",
                entity_id=s.part_id,
            )
        )

    with db_session() as conn:
        latest_sensors = conn.execute(
            """
            SELECT sr.asset_id, a.name, a.production_criticality, sr.temperature_c, sr.vibration_mm_s
            FROM sensor_readings sr
            JOIN assets a ON a.asset_id = sr.asset_id
            WHERE sr.id IN (
                SELECT MAX(id) FROM sensor_readings GROUP BY asset_id
            )
            """
        ).fetchall()

        for row in latest_sensors:
            temp = float(row["temperature_c"])
            vib = float(row["vibration_mm_s"])
            if vib >= RISK_THRESHOLDS["vibration_safe_mm_s"] or temp >= RISK_THRESHOLDS["temperature_safe_c"]:
                sev = "CRITICAL" if (vib >= 6.5 or temp >= 84.0) else "HIGH"
                alerts.append(
                    DashboardAlert(
                        alert_id=f"ALT-AST-{row['asset_id']}",
                        type="HIGH_ASSET_RISK",
                        severity=sev,
                        title=f"Elevated condition signals: {row['name']} ({row['asset_id']})",
                        message=f"Latest readings: {temp:.1f}°C temp, {vib:.2f} mm/s vibration (criticality: {row['production_criticality']}).",
                        entity_type="asset",
                        entity_id=row["asset_id"],
                    )
                )

        due_cutoff = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%d")
        due_wos = conn.execute(
            """
            SELECT wo.work_order_id, wo.asset_id, a.name, wo.description, wo.due_date, wo.priority
            FROM maintenance_work_orders wo
            JOIN assets a ON a.asset_id = wo.asset_id
            WHERE wo.status IN ('OPEN', 'SCHEDULED') AND wo.due_date <= ?
            ORDER BY wo.due_date ASC
            """,
            (due_cutoff,),
        ).fetchall()

        for wo in due_wos:
            alerts.append(
                DashboardAlert(
                    alert_id=f"ALT-WO-{wo['work_order_id']}",
                    type="UPCOMING_WORK_ORDER",
                    severity="HIGH" if wo["priority"] == "HIGH" else "MEDIUM",
                    title=f"Due soon: {wo['work_order_id']} on {wo['name']}",
                    message=f"{wo['description']} (Due {wo['due_date']}).",
                    entity_type="work_order",
                    entity_id=wo["work_order_id"],
                )
            )

    if severity:
        sev_filter = severity.strip().upper()
        alerts = [a for a in alerts if a.severity == sev_filter]

    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    alerts.sort(key=lambda a: order.get(a.severity, 9))
    sliced = alerts[:limit]
    return DashboardAlertsResponse(alerts=sliced, total=len(alerts))


def get_dashboard_trends(metric: str = "demand", range_str: str = "30d") -> DashboardTrendsResponse:
    m = (metric or "demand").strip().lower()
    days = parse_range_days(range_str, default=30)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")

    with db_session() as conn:
        if m == "risk":
            rows = conn.execute(
                """
                SELECT substr(recorded_at, 1, 10) AS day,
                       ROUND(AVG((temperature_c / 95.0) * 40.0 + (vibration_mm_s / 8.0) * 60.0), 1) AS val
                FROM sensor_readings
                WHERE substr(recorded_at, 1, 10) >= ?
                GROUP BY substr(recorded_at, 1, 10)
                ORDER BY day ASC
                """,
                (cutoff,),
            ).fetchall()
        elif m == "inventory":
            total_stock = conn.execute("SELECT COALESCE(SUM(stock_qty), 0) FROM spare_parts").fetchone()[0]
            rows = conn.execute(
                """
                SELECT substr(consumed_at, 1, 10) AS day, SUM(quantity) AS consumed
                FROM consumption_history
                WHERE substr(consumed_at, 1, 10) >= ?
                GROUP BY substr(consumed_at, 1, 10)
                ORDER BY day DESC
                """,
                (cutoff,),
            ).fetchall()
            running = int(total_stock)
            series_rev: list[TrendPoint] = []
            for r in rows:
                series_rev.append(TrendPoint(date=r["day"], value=float(running)))
                running += int(r["consumed"])
            series_rev.reverse()
            return DashboardTrendsResponse(metric="inventory", range=f"{days}d", series=series_rev)
        else:
            m = "demand"
            rows = conn.execute(
                """
                SELECT substr(consumed_at, 1, 10) AS day, SUM(quantity) AS val
                FROM consumption_history
                WHERE substr(consumed_at, 1, 10) >= ?
                GROUP BY substr(consumed_at, 1, 10)
                ORDER BY day ASC
                """,
                (cutoff,),
            ).fetchall()

    return DashboardTrendsResponse(
        metric=m,
        range=f"{days}d",
        series=[TrendPoint(date=r["day"], value=float(r["val"])) for r in rows],
    )
