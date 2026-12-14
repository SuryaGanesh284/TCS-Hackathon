from fastapi.testclient import TestClient

from app.main import app


def test_full_mvp_and_demo_acceptance_scenario():
    with TestClient(app) as client:
        # 1. Health & deterministic seed
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        seed = client.post("/api/v1/demo/seed", json={"reset": True, "seed": 42})
        assert seed.status_code == 200
        assert seed.json()["parts"] == 20
        assert seed.json()["assets"] == 10

        # 2. Dashboard KPIs & Alerts
        summary = client.get("/api/v1/dashboard/summary")
        assert summary.status_code == 200
        assert summary.json()["total_parts"] == 20
        assert summary.json()["low_stock"] >= 1

        alerts = client.get("/api/v1/dashboard/alerts")
        assert alerts.status_code == 200
        assert len(alerts.json()["alerts"]) > 0

        # 3. Inventory & Shortages + 404 consistency
        parts = client.get("/api/v1/inventory/parts")
        assert parts.status_code == 200
        assert parts.json()["total"] == 20

        missing_part = client.get("/api/v1/inventory/parts/SP-999")
        assert missing_part.status_code == 404
        assert missing_part.json()["error_code"] == "PART_NOT_FOUND"

        shortages = client.get("/api/v1/inventory/shortages?horizon_days=30")
        assert shortages.status_code == 200
        assert any(s["part_id"] == "SP-001" for s in shortages.json()["shortages"])

        # 4. Demand Forecast, Reorder & Walk-Forward Accuracy
        forecast = client.post("/api/v1/forecast/demand", json={"part_ids": ["SP-001"], "horizon_days": 30})
        assert forecast.status_code == 200
        assert forecast.json()["forecasts"][0]["predicted_demand"] > 0

        reorders = client.post("/api/v1/forecast/reorder-recommendations", json={"horizon_days": 30, "service_level": 0.95})
        assert reorders.status_code == 200
        sp1_reorder = next(r for r in reorders.json()["recommendations"] if r["part_id"] == "SP-001")
        assert sp1_reorder["lead_time_days"] == 12
        assert sp1_reorder["suggested_order_qty"] > 0

        accuracy = client.get("/api/v1/forecast/accuracy?part_id=SP-001&evaluation_window_days=30")
        assert accuracy.status_code == 200
        assert accuracy.json()["parts_evaluated"] == 1

        # 5. Assets, Readings & Explainable Risk Assessment
        assets = client.get("/api/v1/assets")
        assert assets.status_code == 200
        assert assets.json()["total"] == 10

        readings = client.get("/api/v1/assets/AST-001/readings?range=30d")
        assert readings.status_code == 200
        assert len(readings.json()["readings"]) == 30

        risk = client.post("/api/v1/maintenance/assess-risk", json={"asset_ids": ["AST-001"]})
        assert risk.status_code == 200
        cnc_risk = risk.json()["assessments"][0]
        assert cnc_risk["risk_score"] >= 80
        assert "not a certified failure probability" in cnc_risk["disclaimer"]

        # 6. Maintenance Priorities & Unified Planner (Section 12 Acceptance Scenario)
        priorities = client.get("/api/v1/maintenance/priorities")
        assert priorities.status_code == 200
        assert priorities.json()["priorities"][0]["asset_id"] == "AST-001"

        plan = client.post("/api/v1/planner/generate", json={"planning_horizon_days": 30, "resource_limit": 5})
        assert plan.status_code == 200
        top_action = plan.json()["actions"][0]
        assert top_action["rank"] == 1
        assert top_action["asset_id"] == "AST-001"
        assert top_action["parts_ready"] is False

        bearing_req = next(rp for rp in top_action["required_parts"] if rp["part_id"] == "SP-001")
        assert bearing_req["required_qty"] == 4
        assert bearing_req["available_qty"] == 2
        assert bearing_req["shortage_qty"] == 2

        bearing_proc = next(pa for pa in top_action["procurement_actions"] if pa["part_id"] == "SP-001")
        assert bearing_proc["order_qty"] == 2
        assert bearing_proc["lead_time_days"] == 12

        recs = client.get("/api/v1/planner/recommendations")
        assert recs.status_code == 200
        assert recs.json()["total"] >= 1

        rec_detail = client.get(f"/api/v1/planner/recommendations/{top_action['recommendation_id']}")
        assert rec_detail.status_code == 200
        assert len(rec_detail.json()["reasoning"]) >= 3

        # 7. What-If Simulator
        sim = client.post(
            "/api/v1/planner/simulate",
            json={"part_id": "SP-001", "extra_lead_time_days": 5, "stock_change": -1, "horizon_days": 30},
        )
        assert sim.status_code == 200
        assert sim.json()["scenario"]["shortage_qty"] > sim.json()["baseline"]["shortage_qty"]

        # 8. Grounded Planning Assistant
        suggestions = client.get("/api/v1/assistant/suggestions")
        assert suggestions.status_code == 200
        assert len(suggestions.json()["suggestions"]) >= 3

        for q in [
            "Which parts should I reorder this week?",
            "Which machine is highest risk and why?",
            "Do we have enough bearings for CNC Machine 01?",
            "Which low-priority parts are overstocked?",
        ]:
            ans = client.post("/api/v1/assistant/query", json={"question": q})
            assert ans.status_code == 200
            assert len(ans.json()["supporting_data"]) >= 1
