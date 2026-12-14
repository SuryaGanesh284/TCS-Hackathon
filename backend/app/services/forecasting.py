import json
import math
from datetime import datetime, timedelta, timezone

from app.database import db_session
from app.schemas import (
    APIError,
    ForecastAccuracyResponse,
    ForecastDemandRequest,
    ForecastDemandResponse,
    ForecastPoint,
    PartAccuracyMetric,
    PartForecastSummary,
    ReorderRecommendationItem,
    ReorderRecommendationsResponse,
    ReorderRequest,
    utc_now_iso,
)


def _solve_linear_3x3(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve 3x3 linear system using Gaussian elimination with partial pivoting."""
    m = [row[:] + [rhs] for row, rhs in zip(a, b)]
    n = 3
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[pivot] = m[pivot], m[col]
        diag = m[col][col]
        if abs(diag) < 1e-9:
            return [0.0, 0.0, 0.0]
        for j in range(col, n + 1):
            m[col][j] /= diag
        for r in range(n):
            if r != col:
                factor = m[r][col]
                for j in range(col, n + 1):
                    m[r][j] -= factor * m[col][j]
    return [m[i][n] for i in range(n)]


def _fit_ridge_trend(series: list[float], alpha: float = 2.0) -> tuple[float, float, float]:
    """Fit Ridge regression y ~ w0 + w1*t_norm + w2*is_weekday on daily series."""
    n = len(series)
    if n < 14:
        mean_val = sum(series) / max(n, 1)
        return mean_val, 0.0, 0.0

    now = datetime.now(timezone.utc).date()
    start_date = now - timedelta(days=n - 1)
    xtx = [[0.0] * 3 for _ in range(3)]
    xty = [0.0] * 3

    for idx, y in enumerate(series):
        d = start_date + timedelta(days=idx)
        t_norm = idx / max(n - 1, 1)
        is_wkday = 1.0 if d.weekday() < 5 else 0.0
        feats = [1.0, t_norm, is_wkday]
        for i in range(3):
            xty[i] += feats[i] * y
            for j in range(3):
                xtx[i][j] += feats[i] * feats[j]

    # Do not penalize bias term (index 0)
    xtx[1][1] += alpha
    xtx[2][2] += alpha
    weights = _solve_linear_3x3(xtx, xty)
    return weights[0], weights[1], weights[2]


def _ewma(series: list[float], alpha: float = 0.25) -> float:
    if not series:
        return 0.0
    level = series[0]
    for val in series[1:]:
        level = alpha * val + (1.0 - alpha) * level
    return level


def _daily_series(conn, part_id: str, lookback_days: int = 90) -> tuple[list[str], list[float]]:
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=lookback_days - 1)
    rows = conn.execute(
        """
        SELECT substr(consumed_at, 1, 10) AS day, SUM(quantity) AS qty
        FROM consumption_history
        WHERE part_id = ? AND substr(consumed_at, 1, 10) >= ?
        GROUP BY substr(consumed_at, 1, 10)
        """,
        (part_id, start.strftime("%Y-%m-%d")),
    ).fetchall()
    day_map = {r["day"]: float(r["qty"]) for r in rows}

    dates: list[str] = []
    values: list[float] = []
    for i in range(lookback_days):
        d_str = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        dates.append(d_str)
        values.append(day_map.get(d_str, 0.0))
    return dates, values


def _build_part_forecast(
    part_id: str,
    part_name: str,
    values: list[float],
    horizon_days: int,
    method: str = "auto",
) -> PartForecastSummary:
    n = len(values)
    trailing_14 = sum(values[-14:]) / min(14, max(n, 1))
    ewma_level = _ewma(values, alpha=0.22)
    w0, w1, w2 = _fit_ridge_trend(values, alpha=2.0)

    if method == "moving_average":
        resolved_method = "moving_average"
    elif method == "ewma":
        resolved_method = "ewma"
    elif method == "ridge_trend":
        resolved_method = "ridge_trend"
    else:
        resolved_method = "ridge_ewma_hybrid" if n >= 21 else "ewma"

    today = datetime.now(timezone.utc).date()
    predictions: list[ForecastPoint] = []
    total_pred = 0.0

    for step in range(1, horizon_days + 1):
        target_date = today + timedelta(days=step)
        is_wkday = 1.0 if target_date.weekday() < 5 else 0.0
        t_norm = (n - 1 + step) / max(n - 1, 1)
        ridge_val = max(0.0, w0 + w1 * t_norm + w2 * is_wkday)
        ma_val = max(0.0, trailing_14)
        ewma_adj = max(0.0, ewma_level * (1.12 if is_wkday else 0.65))

        if resolved_method == "moving_average":
            qty = ma_val
        elif resolved_method == "ewma":
            qty = ewma_adj
        elif resolved_method == "ridge_trend":
            qty = ridge_val
        else:
            qty = 0.5 * ewma_adj + 0.5 * ridge_val

        qty_rounded = round(qty, 2)
        total_pred += qty_rounded
        predictions.append(
            ForecastPoint(
                date=target_date.strftime("%Y-%m-%d"),
                quantity=qty_rounded,
                moving_average=round(ma_val, 2),
                ridge_trend=round(ridge_val, 2),
            )
        )

    return PartForecastSummary(
        part_id=part_id,
        part_name=part_name,
        horizon_days=horizon_days,
        predicted_demand=round(total_pred, 1),
        avg_daily_forecast=round(total_pred / max(horizon_days, 1), 3),
        method=resolved_method,
        predictions=predictions,
    )


def generate_demand_forecasts(req: ForecastDemandRequest) -> ForecastDemandResponse:
    forecasts: list[PartForecastSummary] = []
    now_iso = utc_now_iso()

    with db_session() as conn:
        if req.part_ids:
            placeholders = ",".join("?" for _ in req.part_ids)
            parts = conn.execute(
                f"SELECT part_id, name FROM spare_parts WHERE part_id IN ({placeholders}) ORDER BY part_id",
                req.part_ids,
            ).fetchall()
            found_ids = {p["part_id"] for p in parts}
            missing = [pid for pid in req.part_ids if pid not in found_ids]
            if missing:
                raise APIError(404, f"Spare part {missing[0]} was not found", "PART_NOT_FOUND")
        else:
            parts = conn.execute("SELECT part_id, name FROM spare_parts ORDER BY part_id").fetchall()

        for p in parts:
            _, values = _daily_series(conn, p["part_id"], lookback_days=90)
            summary = _build_part_forecast(
                part_id=p["part_id"],
                part_name=p["name"],
                values=values,
                horizon_days=req.horizon_days,
                method=req.method,
            )
            forecasts.append(summary)

            conn.execute(
                """
                INSERT OR REPLACE INTO forecast_snapshots
                (part_id, horizon_days, method, predicted_demand, predictions_json, generated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    summary.part_id,
                    summary.horizon_days,
                    summary.method,
                    summary.predicted_demand,
                    json.dumps([pt.model_dump() for pt in summary.predictions]),
                    now_iso,
                ),
            )

    return ForecastDemandResponse(forecasts=forecasts)


def get_saved_forecast(part_id: str) -> PartForecastSummary:
    with db_session() as conn:
        part = conn.execute("SELECT part_id, name FROM spare_parts WHERE part_id = ?", (part_id,)).fetchone()
        if not part:
            raise APIError(404, f"Spare part {part_id} was not found", "PART_NOT_FOUND")

        snap = conn.execute(
            "SELECT * FROM forecast_snapshots WHERE part_id = ?", (part_id,)
        ).fetchone()

    if snap:
        pts = [ForecastPoint(**item) for item in json.loads(snap["predictions_json"])]
        horizon = int(snap["horizon_days"])
        pred_total = float(snap["predicted_demand"])
        return PartForecastSummary(
            part_id=part["part_id"],
            part_name=part["name"],
            horizon_days=horizon,
            predicted_demand=pred_total,
            avg_daily_forecast=round(pred_total / max(horizon, 1), 3),
            method=snap["method"],
            predictions=pts,
        )

    resp = generate_demand_forecasts(ForecastDemandRequest(part_ids=[part_id], horizon_days=30))
    return resp.forecasts[0]


def _service_z_score(service_level: float) -> float:
    if service_level >= 0.99:
        return 2.33
    if service_level >= 0.95:
        return 1.65
    if service_level >= 0.90:
        return 1.28
    return 1.04


def compute_reorder_recommendations(req: ReorderRequest) -> ReorderRecommendationsResponse:
    z = _service_z_score(req.service_level)
    today = datetime.now(timezone.utc).date()
    horizon_end = (today + timedelta(days=req.horizon_days)).strftime("%Y-%m-%d")

    with db_session() as conn:
        parts = conn.execute("SELECT * FROM spare_parts ORDER BY part_id").fetchall()
        wo_rows = conn.execute(
            """
            SELECT apr.part_id, SUM(apr.quantity_per_maintenance) AS planned_qty
            FROM maintenance_work_orders wo
            JOIN asset_part_requirements apr ON apr.asset_id = wo.asset_id
            WHERE wo.status IN ('OPEN', 'SCHEDULED', 'IN_PROGRESS')
              AND wo.due_date <= ?
            GROUP BY apr.part_id
            """,
            (horizon_end,),
        ).fetchall()
        planned_map = {r["part_id"]: int(r["planned_qty"]) for r in wo_rows}

        recommendations: list[ReorderRecommendationItem] = []
        for p in parts:
            pid = p["part_id"]
            _, values = _daily_series(conn, pid, lookback_days=90)
            fc = _build_part_forecast(pid, p["name"], values, horizon_days=req.horizon_days, method="auto")

            mean_daily = fc.avg_daily_forecast
            hist_mean = sum(values) / max(len(values), 1)
            variance = sum((v - hist_mean) ** 2 for v in values) / max(len(values), 1)
            daily_std = math.sqrt(variance)

            lead_days = int(p["lead_time_days"])
            current_stock = int(p["stock_qty"])
            safety_stock = int(p["safety_stock"])
            planned_qty = planned_map.get(pid, 0)

            expected_lt_demand = round(mean_daily * lead_days, 2)
            dyn_safety = max(safety_stock, math.ceil(z * daily_std * math.sqrt(lead_days)))
            reorder_point = max(safety_stock + 1, math.ceil(expected_lt_demand + safety_stock))

            target_stock = max(
                reorder_point,
                math.ceil(fc.predicted_demand) + safety_stock,
                planned_qty + safety_stock,
            )
            suggested_order_qty = max(0, target_stock - current_stock)

            if suggested_order_qty == 0:
                continue

            if current_stock < planned_qty or current_stock <= 0 or (current_stock <= safety_stock and p["criticality"] == "HIGH"):
                urgency = "CRITICAL"
            elif current_stock <= reorder_point:
                urgency = "HIGH"
            elif current_stock <= target_stock * 0.75:
                urgency = "MEDIUM"
            else:
                urgency = "LOW"

            if current_stock <= reorder_point or current_stock < planned_qty:
                order_by = today.strftime("%Y-%m-%d")
            else:
                buffer_days = max(0, math.floor((current_stock - reorder_point) / max(mean_daily, 0.05)))
                order_by = (today + timedelta(days=buffer_days)).strftime("%Y-%m-%d")

            reasons = [
                f"Stock {current_stock} vs reorder point {reorder_point} ({lead_days}d lead time, {mean_daily:.2f}/day forecast)"
            ]
            if planned_qty > 0:
                reasons.append(f"{planned_qty} units required by upcoming work orders within {req.horizon_days}d")
            if dyn_safety > safety_stock:
                reasons.append(f"demand variability suggests dynamic safety buffer ~{dyn_safety}")

            recommendations.append(
                ReorderRecommendationItem(
                    part_id=pid,
                    part_name=p["name"],
                    category=p["category"],
                    criticality=p["criticality"],
                    current_stock=current_stock,
                    safety_stock=safety_stock,
                    lead_time_days=lead_days,
                    avg_daily_demand=mean_daily,
                    expected_lead_time_demand=expected_lt_demand,
                    planned_maintenance_demand=planned_qty,
                    reorder_point=reorder_point,
                    suggested_order_qty=suggested_order_qty,
                    estimated_order_cost=round(suggested_order_qty * float(p["unit_cost"]), 2),
                    recommended_order_by=order_by,
                    urgency=urgency,
                    reason="; ".join(reasons) + ".",
                )
            )

    urgency_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    recommendations.sort(key=lambda r: (urgency_rank[r.urgency], -r.suggested_order_qty, r.part_id))
    total_cost = round(sum(r.estimated_order_cost for r in recommendations), 2)

    return ReorderRecommendationsResponse(
        horizon_days=req.horizon_days,
        service_level=req.service_level,
        recommendations=recommendations,
        total_estimated_cost=total_cost,
    )


def evaluate_forecast_accuracy(
    part_id: str | None = None,
    evaluation_window_days: int = 30,
) -> ForecastAccuracyResponse:
    eval_days = max(7, min(45, evaluation_window_days))

    with db_session() as conn:
        if part_id:
            parts = conn.execute(
                "SELECT part_id, name FROM spare_parts WHERE part_id = ?", (part_id,)
            ).fetchall()
            if not parts:
                raise APIError(404, f"Spare part {part_id} was not found", "PART_NOT_FOUND")
        else:
            parts = conn.execute("SELECT part_id, name FROM spare_parts ORDER BY part_id").fetchall()

        per_part: list[PartAccuracyMetric] = []
        for p in parts:
            _, values = _daily_series(conn, p["part_id"], lookback_days=90)
            if len(values) <= eval_days + 7:
                continue

            train = values[:-eval_days]
            test = values[-eval_days:]

            history = list(train)
            abs_errors: list[float] = []
            pred_total = 0.0
            actual_total = sum(test)

            for actual in test:
                pred = _ewma(history, alpha=0.22)
                pred_total += pred
                abs_errors.append(abs(actual - pred))
                history.append(actual)

            mae = sum(abs_errors) / len(abs_errors)
            denom = max(actual_total, 1.0)
            mape = (abs(actual_total - pred_total) / denom) * 100.0

            per_part.append(
                PartAccuracyMetric(
                    part_id=p["part_id"],
                    part_name=p["name"],
                    mae=round(mae, 3),
                    mape=round(mape, 1),
                    actual_total=round(actual_total, 1),
                    predicted_total=round(pred_total, 1),
                )
            )

    overall_mae = round(sum(m.mae for m in per_part) / max(len(per_part), 1), 3)
    overall_mape = round(sum(m.mape for m in per_part) / max(len(per_part), 1), 1)
    return ForecastAccuracyResponse(
        mae=overall_mae,
        mape=overall_mape,
        evaluation_window_days=eval_days,
        method="walk_forward_ewma",
        parts_evaluated=len(per_part),
        per_part_metrics=per_part,
    )
