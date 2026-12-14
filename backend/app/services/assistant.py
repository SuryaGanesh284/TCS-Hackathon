import re

from app.schemas import (
    AssessRiskRequest,
    AssistantQueryRequest,
    AssistantQueryResponse,
    AssistantSuggestionsResponse,
    PlannerGenerateRequest,
    ReorderRequest,
    SimulateScenarioRequest,
)
from app.services import assets as asset_service
from app.services import forecasting as fc_service
from app.services import inventory as inv_service
from app.services import planner as planner_service


SUGGESTIONS = [
    "Which parts should I reorder this week?",
    "Which machine is highest risk and why?",
    "Do we have enough bearings for CNC Machine 01?",
    "What should maintenance prioritize first?",
    "Which low-priority parts are overstocked?",
    "What happens if SP-001 supplier lead time increases by 5 days?",
]


def get_suggestions() -> AssistantSuggestionsResponse:
    return AssistantSuggestionsResponse(suggestions=SUGGESTIONS)


def answer_query(req: AssistantQueryRequest) -> AssistantQueryResponse:
    q = req.question.strip()
    ql = q.lower()

    if any(k in ql for k in ("what if", "what happens", "delay", "lead time increase", "extra lead")):
        part_match = re.search(r"\b(SP-\d{3})\b", q, re.IGNORECASE)
        part_id = part_match.group(1).upper() if part_match else "SP-001"
        days_match = re.search(r"(\d+)\s*day", ql)
        extra_days = int(days_match.group(1)) if days_match else 5
        sim = planner_service.simulate_scenario(
            SimulateScenarioRequest(part_id=part_id, extra_lead_time_days=extra_days, stock_change=0)
        )
        return AssistantQueryResponse(
            question=q,
            answer=(
                f"[Simulated Data] If {sim.part_name} ({sim.part_id}) lead time increases by {extra_days} days "
                f"(to {sim.scenario.lead_time_days} days): {sim.impact}"
            ),
            supporting_data=[
                {
                    "entity_type": "spare_part",
                    "entity_id": sim.part_id,
                    "baseline_shortage": sim.baseline.shortage_qty,
                    "scenario_shortage": sim.scenario.shortage_qty,
                    "scenario_lead_time_days": sim.scenario.lead_time_days,
                }
            ],
            source="planner_simulator",
        )

    if any(k in ql for k in ("overstock", "unused", "carrying cost", "excess", "slow-moving")):
        overstocked = inv_service.list_parts(stock_status="OVERSTOCK").items
        if not overstocked:
            return AssistantQueryResponse(
                question=q,
                answer="[Simulated Data] No parts are currently flagged as overstocked.",
                supporting_data=[],
                source="inventory_service",
            )
        summary_list = ", ".join(
            f"{p.name} ({p.part_id}: {p.stock_qty} on hand vs {p.safety_stock} safety stock)"
            for p in overstocked[:5]
        )
        return AssistantQueryResponse(
            question=q,
            answer=(
                f"[Simulated Data] {len(overstocked)} low-velocity parts are currently overstocked and can pause "
                f"replenishment to reduce carrying cost: {summary_list}."
            ),
            supporting_data=[
                {
                    "entity_type": "spare_part",
                    "entity_id": p.part_id,
                    "name": p.name,
                    "stock_qty": p.stock_qty,
                    "safety_stock": p.safety_stock,
                    "avg_daily_usage": p.avg_daily_usage,
                }
                for p in overstocked[:5]
            ],
            source="inventory_service",
        )

    if any(k in ql for k in ("bearing", "enough", "cnc", "ast-001", "sp-001")) and not any(
        k in ql for k in ("highest risk", "riskiest")
    ):
        asset_detail = asset_service.get_asset_detail("AST-001")
        sp1 = inv_service.get_part("SP-001").part
        req_bearing = next((p for p in asset_detail.required_parts if p["part_id"] == "SP-001"), None)
        req_qty = int(req_bearing["quantity_per_maintenance"]) if req_bearing else 4
        shortage = max(0, req_qty - sp1.stock_qty)
        return AssistantQueryResponse(
            question=q,
            answer=(
                f"[Simulated Data] No — {asset_detail.asset.name} (AST-001) requires {req_qty}x {sp1.name} (SP-001) "
                f"for its next maintenance, but inventory only has {sp1.stock_qty} units (shortage of {shortage}). "
                f"Supplier lead time is {sp1.lead_time_days} days, so immediate procurement is recommended."
            ),
            supporting_data=[
                {
                    "entity_type": "asset",
                    "entity_id": "AST-001",
                    "risk_score": asset_detail.asset.risk_score,
                },
                {
                    "entity_type": "spare_part",
                    "entity_id": "SP-001",
                    "available": sp1.stock_qty,
                    "required": req_qty,
                    "shortage": shortage,
                    "lead_time_days": sp1.lead_time_days,
                },
            ],
            source="asset_and_inventory_services",
        )

    if any(k in ql for k in ("highest risk", "riskiest", "risk", "machine", "asset", "vibration", "temperature", "health")):
        risk_resp = asset_service.assess_risk(AssessRiskRequest())
        top = risk_resp.assessments[0]
        top_factors = ", ".join(
            f"{f.name}={f.observed} ({f.impact} impact, +{f.contribution})" for f in top.factors[:3]
        )
        return AssistantQueryResponse(
            question=q,
            answer=(
                f"[Simulated Data] Highest-risk asset is {top.asset_name} ({top.asset_id}) with a prototype risk score of "
                f"{top.risk_score}/100 ({top.risk_level}). Key drivers: {top_factors}. "
                f"Note: {top.disclaimer}"
            ),
            supporting_data=[
                {
                    "entity_type": "asset",
                    "entity_id": a.asset_id,
                    "name": a.asset_name,
                    "risk_score": a.risk_score,
                    "risk_level": a.risk_level,
                }
                for a in risk_resp.assessments[:3]
            ],
            source="asset_risk_service",
        )

    if any(k in ql for k in ("reorder", "order", "shortage", "buy", "stockout", "procure", "week")):
        reorders = fc_service.compute_reorder_recommendations(ReorderRequest(horizon_days=30, service_level=0.95))
        top_recs = reorders.recommendations[:4]
        summary = "; ".join(
            f"{r.part_name} ({r.part_id}): {r.current_stock} on hand, order {r.suggested_order_qty} ({r.urgency}, {r.lead_time_days}d lead)"
            for r in top_recs
        )
        return AssistantQueryResponse(
            question=q,
            answer=f"[Simulated Data] Top spare parts to reorder right away: {summary}.",
            supporting_data=[
                {
                    "entity_type": "spare_part",
                    "entity_id": r.part_id,
                    "name": r.part_name,
                    "current_stock": r.current_stock,
                    "reorder_point": r.reorder_point,
                    "suggested_order_qty": r.suggested_order_qty,
                    "urgency": r.urgency,
                }
                for r in top_recs
            ],
            source="inventory_and_forecast",
        )

    if any(k in ql for k in ("priorit", "maintenance", "plan", "schedule", "work order", "first")):
        plan = planner_service.generate_unified_plan(PlannerGenerateRequest(planning_horizon_days=30, resource_limit=3))
        top_act = plan.actions[0]
        return AssistantQueryResponse(
            question=q,
            answer=(
                f"[Simulated Data] Top maintenance priority is #{top_act.rank} {top_act.asset_name} ({top_act.asset_id}) "
                f"with priority {top_act.priority} (score {top_act.priority_score}). Recommended action: {top_act.recommended_action}."
            ),
            supporting_data=[
                {
                    "entity_type": "asset",
                    "entity_id": a.asset_id,
                    "rank": a.rank,
                    "priority": a.priority,
                    "parts_ready": a.parts_ready,
                    "recommended_action": a.recommended_action,
                }
                for a in plan.actions
            ],
            source="unified_planner_service",
        )

    return AssistantQueryResponse(
        question=q,
        answer=(
            "I can only answer questions grounded in ManuMind AI's simulated plant database (spare parts, shortages, "
            "demand forecasts, asset risk scores, maintenance priorities, and what-if lead-time simulations). "
            "Try asking one of the suggested planning questions."
        ),
        supporting_data=[],
        source="assistant_guardrail",
    )
