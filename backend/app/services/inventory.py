import csv
import io
import re
import uuid
from datetime import datetime, timedelta, timezone

from app.database import db_session
from app.schemas import (
    APIError,
    DataImportResponse,
    InventoryTransactionRequest,
    InventoryTransactionResponse,
    PartUsageResponse,
    ShortageItem,
    ShortagesResponse,
    SparePartCreateRequest,
    SparePartDetailResponse,
    SparePartListResponse,
    SparePartOut,
    SparePartUpdateRequest,
    UsagePoint,
    parse_range_days,
    utc_now_iso,
)


def compute_stock_status(stock_qty: int, safety_stock: int, avg_daily_usage: float = 0.0) -> str:
    if stock_qty <= 0:
        return "OUT_OF_STOCK"
    if stock_qty <= safety_stock:
        return "LOW"
    if stock_qty >= max(safety_stock * 3, 20) and avg_daily_usage < 0.15:
        return "OVERSTOCK"
    return "HEALTHY"


def _normalize_name(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


def _part_usage_map(conn, days: int = 30) -> dict[str, float]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = conn.execute(
        """
        SELECT part_id, COALESCE(SUM(quantity), 0) AS total_qty
        FROM consumption_history
        WHERE substr(consumed_at, 1, 10) >= ?
        GROUP BY part_id
        """,
        (cutoff,),
    ).fetchall()
    return {row["part_id"]: round(float(row["total_qty"]) / max(days, 1), 3) for row in rows}


def _row_to_part_out(row, usage_map: dict[str, float]) -> SparePartOut:
    avg_daily = usage_map.get(row["part_id"], 0.0)
    status = compute_stock_status(row["stock_qty"], row["safety_stock"], avg_daily)
    days_cover = round(row["stock_qty"] / avg_daily, 1) if avg_daily > 0 else None
    return SparePartOut(
        part_id=row["part_id"],
        name=row["name"],
        category=row["category"],
        unit_cost=float(row["unit_cost"]),
        stock_qty=int(row["stock_qty"]),
        safety_stock=int(row["safety_stock"]),
        lead_time_days=int(row["lead_time_days"]),
        supplier_id=row["supplier_id"],
        supplier_name=row["supplier_name"] if "supplier_name" in row.keys() else None,
        criticality=row["criticality"],
        stock_status=status,
        avg_daily_usage=avg_daily,
        days_of_cover=days_cover,
    )


def list_parts(
    search: str | None = None,
    category: str | None = None,
    stock_status: str | None = None,
    skip: int = 0,
    limit: int = 100,
) -> SparePartListResponse:
    with db_session() as conn:
        usage_map = _part_usage_map(conn, days=30)
        rows = conn.execute(
            """
            SELECT sp.*, sup.name AS supplier_name
            FROM spare_parts sp
            LEFT JOIN suppliers sup ON sup.supplier_id = sp.supplier_id
            ORDER BY sp.part_id
            """
        ).fetchall()

    items = [_row_to_part_out(r, usage_map) for r in rows]

    if search:
        q = search.strip().lower()
        items = [p for p in items if q in p.part_id.lower() or q in p.name.lower() or q in p.category.lower()]
    if category:
        cat = category.strip().lower()
        items = [p for p in items if p.category.lower() == cat]
    if stock_status:
        st = stock_status.strip().upper()
        items = [p for p in items if p.stock_status == st]

    total = len(items)
    sliced = items[skip : skip + limit]
    return SparePartListResponse(items=sliced, total=total)


def get_part(part_id: str) -> SparePartDetailResponse:
    with db_session() as conn:
        usage_map = _part_usage_map(conn, days=30)
        row = conn.execute(
            """
            SELECT sp.*, sup.name AS supplier_name
            FROM spare_parts sp
            LEFT JOIN suppliers sup ON sup.supplier_id = sp.supplier_id
            WHERE sp.part_id = ?
            """,
            (part_id,),
        ).fetchone()
        if not row:
            raise APIError(404, f"Spare part {part_id} was not found", "PART_NOT_FOUND")

        linked = conn.execute(
            """
            SELECT a.asset_id, a.name, a.production_criticality, apr.quantity_per_maintenance
            FROM asset_part_requirements apr
            JOIN assets a ON a.asset_id = apr.asset_id
            WHERE apr.part_id = ?
            ORDER BY a.asset_id
            """,
            (part_id,),
        ).fetchall()

    part_out = _row_to_part_out(row, usage_map)
    return SparePartDetailResponse(
        part=part_out,
        stock_status=part_out.stock_status,
        linked_assets=[dict(r) for r in linked],
    )


def create_part(req: SparePartCreateRequest) -> SparePartDetailResponse:
    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM spare_parts WHERE part_id = ?", (req.part_id,)).fetchone()
        if exists:
            raise APIError(409, f"Spare part {req.part_id} already exists", "PART_ALREADY_EXISTS")

        sup_exists = conn.execute("SELECT 1 FROM suppliers WHERE supplier_id = ?", (req.supplier_id,)).fetchone()
        if not sup_exists:
            raise APIError(404, f"Supplier {req.supplier_id} was not found", "SUPPLIER_NOT_FOUND")

        conn.execute(
            """
            INSERT INTO spare_parts
            (part_id, name, category, unit_cost, stock_qty, safety_stock, lead_time_days, supplier_id, criticality)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                req.part_id,
                re.sub(r"\s+", " ", req.name.strip()),
                req.category.strip(),
                req.unit_cost,
                req.stock_qty,
                req.safety_stock,
                req.lead_time_days,
                req.supplier_id,
                req.criticality,
            ),
        )
    return get_part(req.part_id)


def update_part(part_id: str, req: SparePartUpdateRequest) -> SparePartDetailResponse:
    updates = req.model_dump(exclude_none=True)
    if not updates:
        return get_part(part_id)

    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM spare_parts WHERE part_id = ?", (part_id,)).fetchone()
        if not exists:
            raise APIError(404, f"Spare part {part_id} was not found", "PART_NOT_FOUND")

        if "supplier_id" in updates:
            sup_exists = conn.execute(
                "SELECT 1 FROM suppliers WHERE supplier_id = ?", (updates["supplier_id"],)
            ).fetchone()
            if not sup_exists:
                raise APIError(404, f"Supplier {updates['supplier_id']} was not found", "SUPPLIER_NOT_FOUND")

        if "name" in updates:
            updates["name"] = re.sub(r"\s+", " ", updates["name"].strip())

        set_clause = ", ".join(f"{col} = ?" for col in updates.keys())
        conn.execute(
            f"UPDATE spare_parts SET {set_clause} WHERE part_id = ?",
            [*updates.values(), part_id],
        )

    return get_part(part_id)


def get_part_usage(part_id: str, range_str: str = "90d") -> PartUsageResponse:
    days = parse_range_days(range_str, default=90)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")

    with db_session() as conn:
        part = conn.execute("SELECT part_id, name FROM spare_parts WHERE part_id = ?", (part_id,)).fetchone()
        if not part:
            raise APIError(404, f"Spare part {part_id} was not found", "PART_NOT_FOUND")

        rows = conn.execute(
            """
            SELECT substr(consumed_at, 1, 10) AS day, SUM(quantity) AS qty
            FROM consumption_history
            WHERE part_id = ? AND substr(consumed_at, 1, 10) >= ?
            GROUP BY substr(consumed_at, 1, 10)
            ORDER BY day ASC
            """,
            (part_id, cutoff),
        ).fetchall()

    usage_points = [UsagePoint(date=r["day"], quantity=int(r["qty"])) for r in rows]
    total_consumed = sum(p.quantity for p in usage_points)
    avg_daily = round(total_consumed / max(days, 1), 3)
    return PartUsageResponse(
        part_id=part["part_id"],
        part_name=part["name"],
        range=f"{days}d",
        total_consumed=total_consumed,
        avg_daily_usage=avg_daily,
        usage=usage_points,
    )


def get_shortages(horizon_days: int = 30) -> ShortagesResponse:
    horizon_days = max(1, min(365, horizon_days))
    horizon_end = (datetime.now(timezone.utc) + timedelta(days=horizon_days)).strftime("%Y-%m-%d")

    with db_session() as conn:
        usage_map = _part_usage_map(conn, days=30)
        parts = conn.execute("SELECT * FROM spare_parts ORDER BY part_id").fetchall()

        wo_rows = conn.execute(
            """
            SELECT apr.part_id, apr.quantity_per_maintenance, wo.asset_id, a.name AS asset_name
            FROM maintenance_work_orders wo
            JOIN asset_part_requirements apr ON apr.asset_id = wo.asset_id
            JOIN assets a ON a.asset_id = wo.asset_id
            WHERE wo.status IN ('OPEN', 'SCHEDULED', 'IN_PROGRESS')
              AND wo.due_date <= ?
            """,
            (horizon_end,),
        ).fetchall()

    planned_demand: dict[str, int] = {}
    affected_assets: dict[str, list[str]] = {}
    for row in wo_rows:
        pid = row["part_id"]
        planned_demand[pid] = planned_demand.get(pid, 0) + int(row["quantity_per_maintenance"])
        label = f"{row['asset_id']} ({row['asset_name']})"
        if label not in affected_assets.setdefault(pid, []):
            affected_assets[pid].append(label)

    shortages: list[ShortageItem] = []
    for p in parts:
        pid = p["part_id"]
        avail = int(p["stock_qty"])
        safety = int(p["safety_stock"])
        planned = planned_demand.get(pid, 0)
        hist_expected = round(usage_map.get(pid, 0.0) * horizon_days)
        expected = max(planned, hist_expected)
        shortage_qty = max(0, expected - avail)

        if shortage_qty > 0 or avail < safety:
            severity = (
                "CRITICAL"
                if (avail <= 0 or (shortage_qty > 0 and p["criticality"] == "HIGH") or planned > avail)
                else "HIGH"
            )
            shortages.append(
                ShortageItem(
                    part_id=pid,
                    name=p["name"],
                    category=p["category"],
                    criticality=p["criticality"],
                    available=avail,
                    safety_stock=safety,
                    expected_demand=expected,
                    planned_maintenance_demand=planned,
                    shortage_qty=max(shortage_qty, max(0, safety - avail)),
                    lead_time_days=int(p["lead_time_days"]),
                    supplier_id=p["supplier_id"],
                    affected_assets=affected_assets.get(pid, []),
                    severity=severity,
                )
            )

    severity_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    shortages.sort(key=lambda s: (severity_rank.get(s.severity, 9), -s.shortage_qty, s.part_id))
    return ShortagesResponse(horizon_days=horizon_days, shortages=shortages, total=len(shortages))


def record_transaction(req: InventoryTransactionRequest) -> InventoryTransactionResponse:
    now_iso = utc_now_iso()
    tx_id = f"TX-{uuid.uuid4().hex[:8].upper()}"

    with db_session() as conn:
        row = conn.execute("SELECT stock_qty FROM spare_parts WHERE part_id = ?", (req.part_id,)).fetchone()
        if not row:
            raise APIError(404, f"Spare part {req.part_id} was not found", "PART_NOT_FOUND")

        current_qty = int(row["stock_qty"])
        if req.transaction_type == "RECEIPT":
            new_qty = current_qty + abs(req.quantity)
        elif req.transaction_type == "ISSUE":
            issue_qty = abs(req.quantity)
            if current_qty < issue_qty:
                raise APIError(
                    400,
                    f"Insufficient stock for {req.part_id}: available {current_qty}, requested {issue_qty}",
                    "INSUFFICIENT_STOCK",
                )
            new_qty = current_qty - issue_qty
            conn.execute(
                "INSERT INTO consumption_history (part_id, consumed_at, quantity, asset_id) VALUES (?, ?, ?, NULL)",
                (req.part_id, now_iso, issue_qty),
            )
        else:
            new_qty = current_qty + req.quantity
            if new_qty < 0:
                raise APIError(400, "Adjustment cannot reduce stock below zero", "INVALID_ADJUSTMENT")

        conn.execute("UPDATE spare_parts SET stock_qty = ? WHERE part_id = ?", (new_qty, req.part_id))
        conn.execute(
            """
            INSERT INTO inventory_transactions
            (transaction_id, part_id, transaction_type, quantity, stock_after, reference, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (tx_id, req.part_id, req.transaction_type, req.quantity, new_qty, req.reference, now_iso),
        )

    return InventoryTransactionResponse(
        transaction_id=tx_id,
        part_id=req.part_id,
        transaction_type=req.transaction_type,
        quantity=req.quantity,
        stock_after=new_qty,
        reference=req.reference,
        created_at=now_iso,
    )


def import_csv_data(file_bytes: bytes, dataset_type: str) -> DataImportResponse:
    dtype = (dataset_type or "").strip().lower()
    if dtype not in {"spare_parts", "parts"}:
        raise APIError(
            400,
            f"Unsupported dataset_type '{dataset_type}'. Supported: spare_parts",
            "UNSUPPORTED_DATASET_TYPE",
        )

    text = file_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise APIError(400, "CSV file has no header row", "INVALID_CSV")

    imported = 0
    deduplicated = 0
    rejected = 0
    errors: list[str] = []

    with db_session() as conn:
        existing_rows = conn.execute("SELECT part_id, name FROM spare_parts").fetchall()
        name_to_id: dict[str, str] = {_normalize_name(r["name"]): r["part_id"] for r in existing_rows}
        valid_suppliers = {r["supplier_id"] for r in conn.execute("SELECT supplier_id FROM suppliers").fetchall()}

        for idx, raw in enumerate(reader, start=2):
            try:
                clean_name = re.sub(r"\s+", " ", (raw.get("name") or "").strip())
                if not clean_name:
                    raise ValueError("Missing part name")
                norm_name = _normalize_name(clean_name)

                stock_qty = int(float(raw.get("stock_qty", 0)))
                safety_stock = int(float(raw.get("safety_stock", 2)))
                lead_time_days = int(float(raw.get("lead_time_days", 7)))
                unit_cost = float(raw.get("unit_cost", 100.0))
                if stock_qty < 0 or safety_stock < 0 or lead_time_days < 1 or unit_cost < 0:
                    raise ValueError("Negative or invalid numeric values")

                category = (raw.get("category") or "Mechanical").strip().title()
                criticality = (raw.get("criticality") or "MEDIUM").strip().upper()
                if criticality not in {"HIGH", "MEDIUM", "LOW"}:
                    criticality = "MEDIUM"
                supplier_id = (raw.get("supplier_id") or "SUP-001").strip().upper()
                if supplier_id not in valid_suppliers:
                    supplier_id = "SUP-001"

                if norm_name in name_to_id:
                    target_id = name_to_id[norm_name]
                    conn.execute(
                        "UPDATE spare_parts SET stock_qty = stock_qty + ? WHERE part_id = ?",
                        (stock_qty, target_id),
                    )
                    deduplicated += 1
                    continue

                part_id = (raw.get("part_id") or "").strip().upper() or f"SP-{uuid.uuid4().hex[:4].upper()}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO spare_parts
                    (part_id, name, category, unit_cost, stock_qty, safety_stock, lead_time_days, supplier_id, criticality)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (part_id, clean_name, category, unit_cost, stock_qty, safety_stock, lead_time_days, supplier_id, criticality),
                )
                name_to_id[norm_name] = part_id
                imported += 1
            except Exception as exc:
                rejected += 1
                errors.append(f"Row {idx}: {exc}")

    return DataImportResponse(
        dataset_type="spare_parts",
        imported=imported,
        deduplicated=deduplicated,
        rejected=rejected,
        errors=errors[:20],
    )
