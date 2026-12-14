import uuid
from datetime import datetime, timedelta, timezone

from app.config import RISK_DISCLAIMER, RISK_THRESHOLDS, RISK_WEIGHTS
from app.database import db_session
from app.schemas import (
    APIError,
    AssessRiskRequest,
    AssessRiskResponse,
    AssetDetailResponse,
    AssetListResponse,
    AssetReadingsResponse,
    AssetRiskAssessment,
    AssetSummaryOut,
    RiskFactorOut,
    SensorReadingCreateRequest,
    SensorReadingOut,
    WorkOrderCreateRequest,
    WorkOrderListResponse,
    WorkOrderOut,
    WorkOrderUpdateRequest,
    parse_range_days,
    utc_now_iso,
)


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def _normalize_weights(custom: dict[str, float] | None) -> dict[str, float]:
    base = dict(custom or RISK_WEIGHTS)
    total = sum(max(0.0, v) for v in base.values())
    if total <= 0:
        return dict(RISK_WEIGHTS)
    return {k: round(max(0.0, v) / total, 4) for k, v in base.items()}


def _score_vibration(vib: float) -> tuple[float, str]:
    safe = RISK_THRESHOLDS["vibration_safe_mm_s"]
    crit = RISK_THRESHOLDS["vibration_critical_mm_s"]
    if vib <= 2.5:
        score = 10.0
    elif vib <= safe:
        score = 10.0 + ((vib - 2.5) / (safe - 2.5)) * 40.0
    else:
        score = 50.0 + ((vib - safe) / max(crit - safe, 0.1)) * 50.0
    score = _clamp(score)
    impact = "HIGH" if score >= 70 else ("MEDIUM" if score >= 45 else "LOW")
    return round(score, 1), impact


def _score_temperature(temp: float) -> tuple[float, str]:
    safe = RISK_THRESHOLDS["temperature_safe_c"]
    crit = RISK_THRESHOLDS["temperature_critical_c"]
    if temp <= 60.0:
        score = 10.0
    elif temp <= safe:
        score = 10.0 + ((temp - 60.0) / (safe - 60.0)) * 40.0
    else:
        score = 50.0 + ((temp - safe) / max(crit - safe, 0.1)) * 50.0
    score = _clamp(score)
    impact = "HIGH" if score >= 70 else ("MEDIUM" if score >= 45 else "LOW")
    return round(score, 1), impact


def _score_work_orders(open_wos: list) -> tuple[float, str, str]:
    if not open_wos:
        return 15.0, "LOW", "0 open"
    today = datetime.now(timezone.utc).date()
    min_days = 999
    has_high = False
    for wo in open_wos:
        if wo["priority"] in ("CRITICAL", "HIGH"):
            has_high = True
        try:
            due = datetime.strptime(wo["due_date"][:10], "%Y-%m-%d").date()
            min_days = min(min_days, (due - today).days)
        except ValueError:
            pass
    if min_days <= 3:
        score = 92.0
    elif min_days <= 7:
        score = 75.0
    else:
        score = 50.0
    if has_high:
        score = min(100.0, score + 6.0)
    impact = "HIGH" if score >= 70 else ("MEDIUM" if score >= 45 else "LOW")
    return round(score, 1), impact, f"{len(open_wos)} open (earliest {min_days}d)"


def _score_criticality_hours(criticality: str, operating_hours: int) -> tuple[float, str]:
    base = {"HIGH": 75.0, "MEDIUM": 45.0, "LOW": 20.0}.get(criticality.upper(), 45.0)
    hours_bonus = _clamp((operating_hours / 8000.0) * 25.0, 0.0, 25.0)
    score = round(_clamp(base + hours_bonus), 1)
    impact = "HIGH" if score >= 70 else ("MEDIUM" if score >= 45 else "LOW")
    return score, impact


def _risk_level(score: float) -> str:
    if score >= 80:
        return "CRITICAL"
    if score >= 65:
        return "HIGH"
    if score >= 40:
        return "MEDIUM"
    return "LOW"


def _compute_asset_risk(conn, asset_row, weights: dict[str, float]) -> tuple[AssetRiskAssessment, SensorReadingOut | None, int]:
    aid = asset_row["asset_id"]
    latest_row = conn.execute(
        "SELECT * FROM sensor_readings WHERE asset_id = ? ORDER BY recorded_at DESC, id DESC LIMIT 1",
        (aid,),
    ).fetchone()

    open_wos = conn.execute(
        """
        SELECT * FROM maintenance_work_orders
        WHERE asset_id = ? AND status IN ('OPEN', 'SCHEDULED', 'IN_PROGRESS')
        ORDER BY due_date ASC
        """,
        (aid,),
    ).fetchall()

    vib_val = float(latest_row["vibration_mm_s"]) if latest_row else 2.5
    temp_val = float(latest_row["temperature_c"]) if latest_row else 60.0

    vib_sub, vib_imp = _score_vibration(vib_val)
    temp_sub, temp_imp = _score_temperature(temp_val)
    wo_sub, wo_imp, wo_obs = _score_work_orders(open_wos)
    crit_sub, crit_imp = _score_criticality_hours(
        asset_row["production_criticality"], int(asset_row["operating_hours"])
    )

    total_score = round(
        vib_sub * weights["vibration"]
        + temp_sub * weights["temperature"]
        + wo_sub * weights["work_orders"]
        + crit_sub * weights["criticality_hours"],
        1,
    )

    factors = [
        RiskFactorOut(
            name="vibration_mm_s",
            observed=round(vib_val, 2),
            threshold=f"<= {RISK_THRESHOLDS['vibration_safe_mm_s']} mm/s",
            weight=weights["vibration"],
            contribution=round(vib_sub * weights["vibration"], 1),
            impact=vib_imp,
        ),
        RiskFactorOut(
            name="temperature_c",
            observed=round(temp_val, 1),
            threshold=f"<= {RISK_THRESHOLDS['temperature_safe_c']} °C",
            weight=weights["temperature"],
            contribution=round(temp_sub * weights["temperature"], 1),
            impact=temp_imp,
        ),
        RiskFactorOut(
            name="work_order_pressure",
            observed=wo_obs,
            threshold="0 overdue / urgent WOs",
            weight=weights["work_orders"],
            contribution=round(wo_sub * weights["work_orders"], 1),
            impact=wo_imp,
        ),
        RiskFactorOut(
            name="production_criticality",
            observed=f"{asset_row['production_criticality']} ({asset_row['operating_hours']}h)",
            threshold="Criticality & runtime hours",
            weight=weights["criticality_hours"],
            contribution=round(crit_sub * weights["criticality_hours"], 1),
            impact=crit_imp,
        ),
    ]

    latest_out = (
        SensorReadingOut(
            reading_id=f"RD-{latest_row['id']:04d}",
            asset_id=aid,
            recorded_at=latest_row["recorded_at"],
            temperature_c=float(latest_row["temperature_c"]),
            vibration_mm_s=float(latest_row["vibration_mm_s"]),
            pressure=float(latest_row["pressure"]) if latest_row["pressure"] is not None else None,
        )
        if latest_row
        else None
    )

    assessment = AssetRiskAssessment(
        asset_id=aid,
        asset_name=asset_row["name"],
        production_criticality=asset_row["production_criticality"],
        risk_score=total_score,
        risk_level=_risk_level(total_score),
        factors=factors,
        disclaimer=RISK_DISCLAIMER,
    )
    return assessment, latest_out, len(open_wos)


def list_assets(
    search: str | None = None,
    status: str | None = None,
    criticality: str | None = None,
) -> AssetListResponse:
    weights = _normalize_weights(None)
    items: list[AssetSummaryOut] = []

    with db_session() as conn:
        rows = conn.execute("SELECT * FROM assets ORDER BY asset_id").fetchall()
        for r in rows:
            assessment, latest, open_wo_count = _compute_asset_risk(conn, r, weights)
            items.append(
                AssetSummaryOut(
                    asset_id=r["asset_id"],
                    name=r["name"],
                    site=r["site"],
                    production_criticality=r["production_criticality"],
                    status=r["status"],
                    installation_date=r["installation_date"],
                    operating_hours=int(r["operating_hours"]),
                    latest_temperature_c=latest.temperature_c if latest else None,
                    latest_vibration_mm_s=latest.vibration_mm_s if latest else None,
                    risk_score=assessment.risk_score,
                    risk_level=assessment.risk_level,
                    open_work_orders=open_wo_count,
                )
            )

    if search:
        q = search.strip().lower()
        items = [a for a in items if q in a.asset_id.lower() or q in a.name.lower() or q in a.site.lower()]
    if status:
        st = status.strip().upper()
        items = [a for a in items if a.status.upper() == st]
    if criticality:
        cr = criticality.strip().upper()
        items = [a for a in items if a.production_criticality.upper() == cr]

    return AssetListResponse(items=items, total=len(items))


def get_asset_detail(asset_id: str) -> AssetDetailResponse:
    weights = _normalize_weights(None)
    with db_session() as conn:
        row = conn.execute("SELECT * FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
        if not row:
            raise APIError(404, f"Asset {asset_id} was not found", "ASSET_NOT_FOUND")

        assessment, latest, open_wo_count = _compute_asset_risk(conn, row, weights)

        req_parts = conn.execute(
            """
            SELECT apr.part_id, sp.name, sp.stock_qty, sp.safety_stock, sp.lead_time_days,
                   apr.quantity_per_maintenance
            FROM asset_part_requirements apr
            JOIN spare_parts sp ON sp.part_id = apr.part_id
            WHERE apr.asset_id = ?
            ORDER BY apr.part_id
            """,
            (asset_id,),
        ).fetchall()

        wos = conn.execute(
            """
            SELECT wo.*, a.name AS asset_name, a.production_criticality
            FROM maintenance_work_orders wo
            JOIN assets a ON a.asset_id = wo.asset_id
            WHERE wo.asset_id = ?
            ORDER BY wo.due_date ASC
            """,
            (asset_id,),
        ).fetchall()

    summary = AssetSummaryOut(
        asset_id=row["asset_id"],
        name=row["name"],
        site=row["site"],
        production_criticality=row["production_criticality"],
        status=row["status"],
        installation_date=row["installation_date"],
        operating_hours=int(row["operating_hours"]),
        latest_temperature_c=latest.temperature_c if latest else None,
        latest_vibration_mm_s=latest.vibration_mm_s if latest else None,
        risk_score=assessment.risk_score,
        risk_level=assessment.risk_level,
        open_work_orders=open_wo_count,
    )

    return AssetDetailResponse(
        asset=summary,
        latest_readings=latest,
        risk_assessment=assessment,
        required_parts=[dict(r) for r in req_parts],
        work_orders=[WorkOrderOut(**dict(w)) for w in wos],
    )


def get_asset_readings(asset_id: str, range_str: str = "30d") -> AssetReadingsResponse:
    days = parse_range_days(range_str, default=30)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")

    with db_session() as conn:
        asset = conn.execute("SELECT asset_id, name FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
        if not asset:
            raise APIError(404, f"Asset {asset_id} was not found", "ASSET_NOT_FOUND")

        rows = conn.execute(
            """
            SELECT id, asset_id, recorded_at, temperature_c, vibration_mm_s, pressure
            FROM sensor_readings
            WHERE asset_id = ? AND substr(recorded_at, 1, 10) >= ?
            ORDER BY recorded_at ASC, id ASC
            """,
            (asset_id, cutoff),
        ).fetchall()

    readings = [
        SensorReadingOut(
            reading_id=f"RD-{r['id']:04d}",
            asset_id=r["asset_id"],
            recorded_at=r["recorded_at"],
            temperature_c=float(r["temperature_c"]),
            vibration_mm_s=float(r["vibration_mm_s"]),
            pressure=float(r["pressure"]) if r["pressure"] is not None else None,
        )
        for r in rows
    ]
    return AssetReadingsResponse(
        asset_id=asset["asset_id"],
        asset_name=asset["name"],
        range=f"{days}d",
        readings=readings,
    )


def add_asset_reading(asset_id: str, req: SensorReadingCreateRequest) -> SensorReadingOut:
    ts = req.recorded_at or utc_now_iso()
    with db_session() as conn:
        asset = conn.execute("SELECT 1 FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
        if not asset:
            raise APIError(404, f"Asset {asset_id} was not found", "ASSET_NOT_FOUND")

        cur = conn.execute(
            """
            INSERT INTO sensor_readings (asset_id, recorded_at, temperature_c, vibration_mm_s, pressure)
            VALUES (?, ?, ?, ?, ?)
            """,
            (asset_id, ts, req.temperature_c, req.vibration_mm_s, req.pressure),
        )
        row_id = cur.lastrowid

    return SensorReadingOut(
        reading_id=f"RD-{row_id:04d}",
        asset_id=asset_id,
        recorded_at=ts,
        temperature_c=req.temperature_c,
        vibration_mm_s=req.vibration_mm_s,
        pressure=req.pressure,
    )


def assess_risk(req: AssessRiskRequest) -> AssessRiskResponse:
    weights = _normalize_weights(req.weights.model_dump() if req.weights else None)
    assessments: list[AssetRiskAssessment] = []

    with db_session() as conn:
        if req.asset_ids:
            placeholders = ",".join("?" for _ in req.asset_ids)
            rows = conn.execute(
                f"SELECT * FROM assets WHERE asset_id IN ({placeholders}) ORDER BY asset_id",
                req.asset_ids,
            ).fetchall()
            found = {r["asset_id"] for r in rows}
            missing = [aid for aid in req.asset_ids if aid not in found]
            if missing:
                raise APIError(404, f"Asset {missing[0]} was not found", "ASSET_NOT_FOUND")
        else:
            rows = conn.execute("SELECT * FROM assets ORDER BY asset_id").fetchall()

        for r in rows:
            assessment, _, _ = _compute_asset_risk(conn, r, weights)
            assessments.append(assessment)

    assessments.sort(key=lambda a: -a.risk_score)
    return AssessRiskResponse(
        assessments=assessments,
        weights_used=weights,
        disclaimer=RISK_DISCLAIMER,
    )


def list_work_orders(
    status: str | None = None,
    priority: str | None = None,
    asset_id: str | None = None,
) -> WorkOrderListResponse:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT wo.*, a.name AS asset_name, a.production_criticality
            FROM maintenance_work_orders wo
            JOIN assets a ON a.asset_id = wo.asset_id
            ORDER BY CASE wo.status WHEN 'OPEN' THEN 0 WHEN 'IN_PROGRESS' THEN 1 WHEN 'SCHEDULED' THEN 2 ELSE 3 END,
                     wo.due_date ASC
            """
        ).fetchall()

    items = [WorkOrderOut(**dict(r)) for r in rows]
    if status:
        st = status.strip().upper()
        items = [w for w in items if w.status.upper() == st]
    if priority:
        pr = priority.strip().upper()
        items = [w for w in items if w.priority.upper() == pr]
    if asset_id:
        aid = asset_id.strip().upper()
        items = [w for w in items if w.asset_id.upper() == aid]

    return WorkOrderListResponse(items=items, total=len(items))


def create_work_order(req: WorkOrderCreateRequest) -> WorkOrderOut:
    wo_id = f"WO-{uuid.uuid4().hex[:4].upper()}"
    with db_session() as conn:
        asset = conn.execute(
            "SELECT asset_id, name, production_criticality FROM assets WHERE asset_id = ?",
            (req.asset_id,),
        ).fetchone()
        if not asset:
            raise APIError(404, f"Asset {req.asset_id} was not found", "ASSET_NOT_FOUND")

        conn.execute(
            """
            INSERT INTO maintenance_work_orders
            (work_order_id, asset_id, description, priority, status, due_date, completed_at)
            VALUES (?, ?, ?, ?, 'OPEN', ?, NULL)
            """,
            (wo_id, req.asset_id, req.description.strip(), req.priority, req.due_date[:10]),
        )

    return WorkOrderOut(
        work_order_id=wo_id,
        asset_id=req.asset_id,
        asset_name=asset["name"],
        production_criticality=asset["production_criticality"],
        description=req.description.strip(),
        priority=req.priority,
        status="OPEN",
        due_date=req.due_date[:10],
        completed_at=None,
    )


def update_work_order(work_order_id: str, req: WorkOrderUpdateRequest) -> WorkOrderOut:
    updates = req.model_dump(exclude_none=True)
    with db_session() as conn:
        existing = conn.execute(
            "SELECT * FROM maintenance_work_orders WHERE work_order_id = ?",
            (work_order_id,),
        ).fetchone()
        if not existing:
            raise APIError(404, f"Work order {work_order_id} was not found", "WORK_ORDER_NOT_FOUND")

        if updates.get("status") == "COMPLETED" and not existing["completed_at"]:
            updates["completed_at"] = utc_now_iso()
        if "due_date" in updates:
            updates["due_date"] = updates["due_date"][:10]

        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            conn.execute(
                f"UPDATE maintenance_work_orders SET {set_clause} WHERE work_order_id = ?",
                [*updates.values(), work_order_id],
            )

        row = conn.execute(
            """
            SELECT wo.*, a.name AS asset_name, a.production_criticality
            FROM maintenance_work_orders wo
            JOIN assets a ON a.asset_id = wo.asset_id
            WHERE wo.work_order_id = ?
            """,
            (work_order_id,),
        ).fetchone()

    return WorkOrderOut(**dict(row))
