import json
import math
import uuid
from datetime import datetime, timedelta, timezone

from app.config import RISK_DISCLAIMER
from app.database import db_session
from app.schemas import (
    APIError,
    MaintenancePrioritiesResponse,
    MaintenancePriorityItem,
    PlannerActionItem,
    PlannerGenerateRequest,
    PlannerGenerateResponse,
    PlannerPartRequirement,
    PlannerProcurementAction,
    RecommendationDetailResponse,
    RecommendationListResponse,
    RecommendationStatusUpdate,
    SimulateScenarioRequest,
    SimulateScenarioResponse,
    SimulationSnapshot,
    utc_now_iso,
)
from app.services.assets import _compute_asset_risk, _normalize_weights
from app.services.forecasting import _build_part_forecast, _daily_series


def _priority_level(score: float) -> str:
    if score >= 78:
        return "CRITICAL"
    if score >= 60:
        return "HIGH"
    if score >= 40:
        return "MEDIUM"
    return "LOW"


def get_maintenance_priorities(limit: int = 10, horizon_days: int = 30) -> MaintenancePrioritiesResponse:
    weights = _normalize_weights(None)
    today = datetime.now(timezone.utc).date()
    items: list[MaintenancePriorityItem] = []

    with db_session() as conn:
        assets = conn.execute("SELECT * FROM assets ORDER BY asset_id").fetchall()
        for a in assets:
            aid = a["asset_id"]
            assessment, latest, _ = _compute_asset_risk(conn, a, weights)

            open_wos = conn.execute(
                """
                SELECT * FROM maintenance_work_orders
                WHERE asset_id = ? AND status IN ('OPEN', 'SCHEDULED', 'IN_PROGRESS')
                ORDER BY due_date ASC
                """,
                (aid,),
            ).fetchall()

            req_parts = conn.execute(
                """
                SELECT apr.part_id, sp.name, sp.stock_qty, apr.quantity_per_maintenance
                FROM asset_part_requirements apr
                JOIN spare_parts sp ON sp.part_id = apr.part_id
                WHERE apr.asset_id = ?
                """,
                (aid,),
            ).fetchall()

            crit_score = {"HIGH": 100.0, "MEDIUM": 60.0, "LOW": 30.0}.get(a["production_criticality"], 50.0)

            earliest_due: str | None = open_wos[0]["due_date"] if open_wos else None
            due_score = 20.0
            if earliest_due:
                try:
                    days_until = (datetime.strptime(earliest_due[:10], "%Y-%m-%d").date() - today).days
                    if days_until <= 3:
                        due_score = 95.0
                    elif days_until <= 7:
                        due_score = 78.0
                    elif days_until <= 14:
                        due_score = 55.0
                    else:
                        due_score = 35.0
                except ValueError:
                    due_score = 40.0

            missing = [p for p in req_parts if int(p["stock_qty"]) < int(p["quantity_per_maintenance"])]
            parts_ready = len(missing) == 0
            readiness_urgency = 90.0 if missing else 25.0

            priority_score = round(
                0.45 * assessment.risk_score
                + 0.25 * crit_score
                + 0.20 * due_score
                + 0.10 * readiness_urgency,
                1,
            )

            reasons = [
                f"Risk score {assessment.risk_score}/100 ({assessment.risk_level})",
                f"Production criticality: {a['production_criticality']}",
            ]
            if latest and (latest.vibration_mm_s >= 4.5 or latest.temperature_c >= 75.0):
                reasons.append(
                    f"Elevated sensors: {latest.temperature_c:.1f}°C temp, {latest.vibration_mm_s:.2f} mm/s vibration"
                )
            if earliest_due:
                reasons.append(f"Earliest open work order due {earliest_due}")
            if missing:
                missing_names = ", ".join(
                    f"{m['part_id']} (need {m['quantity_per_maintenance']}, have {m['stock_qty']})" for m in missing
                )
                reasons.append(f"Spare parts shortage: {missing_names}")
            else:
                reasons.append("All mapped spare parts currently in stock")

            items.append(
                MaintenancePriorityItem(
                    rank=0,
                    asset_id=aid,
                    asset_name=a["name"],
                    site=a["site"],
                    production_criticality=a["production_criticality"],
                    risk_score=assessment.risk_score,
                    priority_score=priority_score,
                    priority=_priority_level(priority_score),
                    parts_ready=parts_ready,
                    missing_parts_count=len(missing),
                    earliest_due_date=earliest_due,
                    reasons=reasons,
                )
            )

    items.sort(key=lambda x: (-x.priority_score, -x.risk_score, x.asset_id))
    sliced = items[:limit]
    for idx, item in enumerate(sliced, start=1):
        item.rank = idx

    return MaintenancePrioritiesResponse(
        priorities=sliced,
        total=len(items),
        disclaimer=RISK_DISCLAIMER,
    )


def generate_unified_plan(req: PlannerGenerateRequest) -> PlannerGenerateResponse:
    plan_id = f"PLAN-{uuid.uuid4().hex[:6].upper()}"
    now_iso = utc_now_iso()
    priorities_resp = get_maintenance_priorities(limit=req.resource_limit, horizon_days=req.planning_horizon_days)

    actions: list[PlannerActionItem] = []

    with db_session() as conn:
        part_rows = conn.execute(
            """
            SELECT sp.*, sup.name AS supplier_name
            FROM spare_parts sp
            LEFT JOIN suppliers sup ON sup.supplier_id = sp.supplier_id
            """
        ).fetchall()
        part_meta = {r["part_id"]: dict(r) for r in part_rows}
        remaining_stock = {r["part_id"]: int(r["stock_qty"]) for r in part_rows}

        for item in priorities_resp.priorities:
            aid = item.asset_id
            req_rows = conn.execute(
                """
                SELECT apr.part_id, apr.quantity_per_maintenance
                FROM asset_part_requirements apr
                WHERE apr.asset_id = ?
                ORDER BY apr.part_id
                """,
                (aid,),
            ).fetchall()

            open_wo = conn.execute(
                """
                SELECT description, due_date FROM maintenance_work_orders
                WHERE asset_id = ? AND status IN ('OPEN', 'SCHEDULED', 'IN_PROGRESS')
                ORDER BY due_date ASC LIMIT 1
                """,
                (aid,),
            ).fetchone()

            required_parts: list[PlannerPartRequirement] = []
            procurement_actions: list[PlannerProcurementAction] = []

            for r in req_rows:
                pid = r["part_id"]
                meta = part_meta[pid]
                req_qty = int(r["quantity_per_maintenance"])
                avail_qty = max(0, remaining_stock.get(pid, 0))
                allocated = min(req_qty, avail_qty)
                remaining_stock[pid] = avail_qty - allocated
                shortage_qty = max(0, req_qty - avail_qty)

                required_parts.append(
                    PlannerPartRequirement(
                        part_id=pid,
                        part_name=meta["name"],
                        required_qty=req_qty,
                        available_qty=avail_qty,
                        shortage_qty=shortage_qty,
                        lead_time_days=int(meta["lead_time_days"]),
                    )
                )

                if shortage_qty > 0:
                    safety_topup = max(0, int(meta["safety_stock"]) - (avail_qty - allocated))
                    rec_total = shortage_qty + safety_topup
                    procurement_actions.append(
                        PlannerProcurementAction(
                            part_id=pid,
                            part_name=meta["name"],
                            order_qty=shortage_qty,
                            recommended_total_order_qty=rec_total,
                            lead_time_days=int(meta["lead_time_days"]),
                            supplier_id=meta["supplier_id"],
                            supplier_name=meta["supplier_name"] or meta["supplier_id"],
                            estimated_cost=round(shortage_qty * float(meta["unit_cost"]), 2),
                        )
                    )

            parts_ready_for_plan = len(procurement_actions) == 0
            wo_desc = open_wo["description"] if open_wo else "Preventive inspection & condition check"

            if not parts_ready_for_plan:
                shortage_summary = ", ".join(
                    f"{pa.part_name} ({pa.part_id}: short {pa.order_qty}, {pa.lead_time_days}d lead time)"
                    for pa in procurement_actions
                )
                recommended_action = (
                    f"{wo_desc} — Expedite spare part procurement first ({shortage_summary})"
                )
                explanation = (
                    f"{item.asset_name} ({aid}) has {item.priority} priority (risk {item.risk_score}/100, "
                    f"criticality {item.production_criticality}) but lacks required spare parts: {shortage_summary}. "
                    f"Issue immediate purchase order before scheduling full repair."
                )
            else:
                recommended_action = f"{wo_desc} — Parts ready, schedule maintenance"
                explanation = (
                    f"{item.asset_name} ({aid}) has {item.priority} priority (risk {item.risk_score}/100, "
                    f"criticality {item.production_criticality}) with all required spare parts available in inventory."
                )

            reasoning = list(item.reasons)
            for pa in procurement_actions:
                reasoning.append(
                    f"Order at least {pa.order_qty}x {pa.part_id} ({pa.part_name}) from {pa.supplier_name} "
                    f"({pa.lead_time_days}d lead time; {pa.recommended_total_order_qty}x restores safety stock)."
                )

            rec_id = f"REC-{uuid.uuid4().hex[:6].upper()}"
            action = PlannerActionItem(
                recommendation_id=rec_id,
                rank=item.rank,
                asset_id=aid,
                asset_name=item.asset_name,
                priority=item.priority,
                risk_score=item.risk_score,
                priority_score=item.priority_score,
                recommended_action=recommended_action,
                parts_ready=parts_ready_for_plan,
                required_parts=required_parts,
                procurement_actions=procurement_actions,
                explanation=explanation,
                reasoning=reasoning,
                status="PENDING",
            )
            actions.append(action)

            primary_part_id = (
                procurement_actions[0].part_id
                if procurement_actions
                else (required_parts[0].part_id if required_parts else None)
            )
            rec_type = "PROCURE_AND_MAINTAIN" if procurement_actions else "PREVENTIVE_MAINTENANCE"
            conn.execute(
                """
                INSERT INTO recommendations
                (recommendation_id, created_at, asset_id, part_id, type, priority, explanation, status, plan_id, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec_id,
                    now_iso,
                    aid,
                    primary_part_id,
                    rec_type,
                    item.priority,
                    explanation,
                    "PENDING",
                    plan_id,
                    json.dumps(action.model_dump()),
                ),
            )

    return PlannerGenerateResponse(
        plan_id=plan_id,
        created_at=now_iso,
        planning_horizon_days=req.planning_horizon_days,
        resource_limit=req.resource_limit,
        actions=actions,
        disclaimer=RISK_DISCLAIMER,
    )


def list_recommendations(
    status: str | None = None,
    priority: str | None = None,
    limit: int = 20,
) -> RecommendationListResponse:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM recommendations ORDER BY created_at DESC, rowid ASC"
        ).fetchall()

    if not rows:
        generate_unified_plan(PlannerGenerateRequest(planning_horizon_days=30, resource_limit=5))
        with db_session() as conn:
            rows = conn.execute(
                "SELECT * FROM recommendations ORDER BY created_at DESC, rowid ASC"
            ).fetchall()

    items: list[PlannerActionItem] = []
    for r in rows:
        if r["payload_json"]:
            item = PlannerActionItem(**json.loads(r["payload_json"]))
            item.status = r["status"]
            items.append(item)

    if status:
        st = status.strip().upper()
        items = [x for x in items if x.status.upper() == st]
    if priority:
        pr = priority.strip().upper()
        items = [x for x in items if x.priority.upper() == pr]

    items.sort(key=lambda x: (x.rank, -x.priority_score))
    sliced = items[:limit]
    return RecommendationListResponse(recommendations=sliced, total=len(items))


def get_recommendation_detail(recommendation_id: str) -> RecommendationDetailResponse:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM recommendations WHERE recommendation_id = ?",
            (recommendation_id,),
        ).fetchone()
    if not row or not row["payload_json"]:
        raise APIError(404, f"Recommendation {recommendation_id} was not found", "RECOMMENDATION_NOT_FOUND")

    item = PlannerActionItem(**json.loads(row["payload_json"]))
    item.status = row["status"]
    return RecommendationDetailResponse(recommendation=item, reasoning=item.reasoning)


def update_recommendation_status(
    recommendation_id: str, payload: RecommendationStatusUpdate
) -> RecommendationDetailResponse:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM recommendations WHERE recommendation_id = ?",
            (recommendation_id,),
        ).fetchone()
        if not row:
            raise APIError(404, f"Recommendation {recommendation_id} was not found", "RECOMMENDATION_NOT_FOUND")
        conn.execute(
            "UPDATE recommendations SET status = ? WHERE recommendation_id = ?",
            (payload.status, recommendation_id),
        )
    return get_recommendation_detail(recommendation_id)


def simulate_scenario(req: SimulateScenarioRequest) -> SimulateScenarioResponse:
    horizon_end = (datetime.now(timezone.utc).date() + timedelta(days=req.horizon_days)).strftime("%Y-%m-%d")

    with db_session() as conn:
        part = conn.execute("SELECT * FROM spare_parts WHERE part_id = ?", (req.part_id,)).fetchone()
        if not part:
            raise APIError(404, f"Spare part {req.part_id} was not found", "PART_NOT_FOUND")

        _, values = _daily_series(conn, req.part_id, lookback_days=90)
        fc = _build_part_forecast(req.part_id, part["name"], values, horizon_days=req.horizon_days, method="auto")

        wo_rows = conn.execute(
            """
            SELECT apr.quantity_per_maintenance, a.asset_id, a.name
            FROM maintenance_work_orders wo
            JOIN asset_part_requirements apr ON apr.asset_id = wo.asset_id
            JOIN assets a ON a.asset_id = wo.asset_id
            WHERE apr.part_id = ?
              AND wo.status IN ('OPEN', 'SCHEDULED', 'IN_PROGRESS')
              AND wo.due_date <= ?
            """,
            (req.part_id, horizon_end),
        ).fetchall()

    planned_qty = sum(int(r["quantity_per_maintenance"]) for r in wo_rows)
    affected_assets = [f"{r['asset_id']} ({r['name']})" for r in wo_rows]

    avg_daily = fc.avg_daily_forecast
    base_stock = int(part["stock_qty"])
    base_lead = int(part["lead_time_days"])
    base_lt_demand = round(avg_daily * base_lead, 2)
    base_horizon_demand = round(max(float(planned_qty), fc.predicted_demand), 1)
    base_shortage_qty = max(0, math.ceil(base_horizon_demand) - base_stock)

    scen_stock = max(0, base_stock + req.stock_change)
    scen_lead = max(1, base_lead + req.extra_lead_time_days)
    scen_lt_demand = round(avg_daily * scen_lead, 2)
    effective_horizon = max(req.horizon_days, scen_lead)
    scen_horizon_demand = round(max(float(planned_qty), avg_daily * effective_horizon), 1)
    scen_shortage_qty = max(0, math.ceil(scen_horizon_demand) - scen_stock)

    baseline = SimulationSnapshot(
        stock_qty=base_stock,
        lead_time_days=base_lead,
        expected_lead_time_demand=base_lt_demand,
        expected_horizon_demand=base_horizon_demand,
        shortage=base_shortage_qty > 0,
        shortage_qty=base_shortage_qty,
        days_of_cover=round(base_stock / avg_daily, 1) if avg_daily > 0 else None,
    )
    scenario = SimulationSnapshot(
        stock_qty=scen_stock,
        lead_time_days=scen_lead,
        expected_lead_time_demand=scen_lt_demand,
        expected_horizon_demand=scen_horizon_demand,
        shortage=scen_shortage_qty > 0,
        shortage_qty=scen_shortage_qty,
        days_of_cover=round(scen_stock / avg_daily, 1) if avg_daily > 0 else None,
    )

    delta_shortage = scen_shortage_qty - base_shortage_qty
    if scen_shortage_qty > 0 and not baseline.shortage:
        impact = (
            f"New stockout triggered for {part['name']} ({req.part_id}): shortage shifts from 0 to {scen_shortage_qty} units "
            f"under {scen_lead}d lead time and {scen_stock} stock."
        )
    elif delta_shortage > 0:
        impact = (
            f"Shortage worsens by +{delta_shortage} units (from {base_shortage_qty} to {scen_shortage_qty}) "
            f"with {scen_lead}d lead time; reorder immediately to protect {', '.join(affected_assets) or 'linked assets'}."
        )
    elif delta_shortage < 0:
        impact = f"Shortage improves by {abs(delta_shortage)} units (now {scen_shortage_qty} short)."
    else:
        impact = f"No net change in shortage ({scen_shortage_qty} units short under simulated conditions)."

    return SimulateScenarioResponse(
        part_id=req.part_id,
        part_name=part["name"],
        baseline=baseline,
        scenario=scenario,
        affected_assets=affected_assets,
        impact=impact,
    )
