from datetime import date, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from sqlalchemy import text

from app.domain.freshness import classify_freshness
from app.domain.inventory import project_inventory
from app.domain.invoice_matching import match_invoices
from app.domain.procurement import procurement_analytics
from app.domain.risk_engine import score_risk
from app.domain.simulation import simulate_scenario
from app.domain.supplier_metrics import calculate_supplier_metrics
from app.domain.supplier_ranking import rank_suppliers
from app.events.processor import apply_event
from app.events.worker import process_outbox

router = APIRouter(prefix="/api/v1")


def require_admin(request: Request, token: str | None) -> None:
    settings = request.app.state.settings
    if settings.app_env != "development" or not settings.admin_mutations_enabled or settings.admin_mutation_token is None or token != settings.admin_mutation_token.get_secret_value():
        raise HTTPException(403, "Development administrative access is disabled")


def rows(db, name: str) -> list[dict]:
    return [dict(x) for x in db.execute(text(f"SELECT * FROM {name}")).mappings().all()]


def freshness_metadata(db, effective_date: date) -> dict:
    current = int(db.execute(text("SELECT coalesce(max(version),0) FROM operational_state WHERE status='CURRENT'")).scalar_one())
    projection = db.execute(text("SELECT min(operational_version) version, max(last_evaluated_at) evaluated_at FROM risk_alerts WHERE status='ACTIVE'")).mappings().one()
    version = projection["version"]
    jobs = db.execute(text("SELECT o.status FROM phase2_outbox o JOIN phase2_events e USING(event_id) WHERE e.operational_version > :version"), {"version": version if version is not None else -1}).scalars().all()
    return {"effective_business_date": effective_date, "current_operational_version": current, "projection_version": version, "last_evaluated_at": projection["evaluated_at"], **classify_freshness(current, version, list(jobs))}


@router.get("/dashboard")
def dashboard(request: Request):
    with request.app.state.db.sql.connect() as db:
        analytics = procurement_analytics(
            rows(db, "purchase_orders"),
            rows(db, "purchase_order_lines"),
            rows(db, "shipments"),
            rows(db, "goods_receipts"),
            rows(db, "invoice_lines"),
        )
        delayed = db.execute(
            text("SELECT count(*) FROM shipments WHERE current_eta>original_eta")
        ).scalar_one()
        return {
            "effective_business_date": str(request.app.state.clock.effective_date),
            **freshness_metadata(db, request.app.state.clock.effective_date),
            "operational_version": freshness_metadata(db, request.app.state.clock.effective_date)["current_operational_version"],
            "data_freshness": freshness_metadata(db, request.app.state.clock.effective_date)["freshness"],
            "delayed_shipments": delayed,
            **analytics,
        }


@router.get("/suppliers/{supplier_id}/performance")
def supplier_performance(request: Request, supplier_id: str):
    with request.app.state.db.sql.connect() as db:
        result = calculate_supplier_metrics(
            supplier_id,
            orders=rows(db, "purchase_orders"),
            lines=rows(db, "purchase_order_lines"),
            receipts=rows(db, "goods_receipts"),
            invoices=rows(db, "invoice_lines"),
            end=request.app.state.clock.effective_date,
            start=request.app.state.clock.effective_date - timedelta(days=90),
        )
    if result["otif_denominator"] == 0 and not result["supplier_id"]:
        raise HTTPException(404, "Supplier not found")
    return result


@router.get("/procurement/analytics")
def procurement(request: Request):
    with request.app.state.db.sql.connect() as db:
        return procurement_analytics(
            rows(db, "purchase_orders"),
            rows(db, "purchase_order_lines"),
            rows(db, "shipments"),
            rows(db, "goods_receipts"),
            rows(db, "invoice_lines"),
        )


@router.get("/suppliers/{supplier_id}/dependencies")
def dependencies(request: Request, supplier_id: str):
    with request.app.state.db.sql.connect() as db:
        direct = [
            dict(x)
            for x in db.execute(
                text(
                    "SELECT sp.sku_id,p.name,p.product_type FROM supplier_products sp JOIN products p USING(sku_id) WHERE sp.supplier_id=:id AND sp.approved ORDER BY sp.sku_id"
                ),
                {"id": supplier_id},
            )
            .mappings()
            .all()
        ]
        component = [
            dict(x)
            for x in db.execute(
                text(
                    "SELECT b.parent_sku,p.name,b.component_sku,b.quantity_per_unit FROM bill_of_materials b JOIN products p ON p.sku_id=b.parent_sku WHERE b.component_sku IN (SELECT sku_id FROM supplier_products WHERE supplier_id=:id AND approved) ORDER BY b.parent_sku"
                ),
                {"id": supplier_id},
            )
            .mappings()
            .all()
        ]
    return {
        "supplier_id": supplier_id,
        "direct_products": direct,
        "component_dependencies": component,
        "quantification_limitations": [
            "Assembly schedules are not available, so component exposure is not asserted to be a finished-goods shortage."
        ],
    }


@router.get("/products/{sku_id}/alternative-suppliers")
def alternatives(
    request: Request, sku_id: str, quantity: int = 30, required_date: date | None = None
):
    with request.app.state.db.sql.connect() as db:
        suppliers = rows(db, "suppliers")
        relationships = rows(db, "supplier_products")
        result = rank_suppliers(
            sku_id=sku_id,
            required_quantity=quantity,
            required_date=required_date or request.app.state.clock.day(4),
            suppliers=suppliers,
            relationships=relationships,
            as_of=request.app.state.clock.effective_date,
        )
    names = {x["supplier_id"]: x["name"] for x in suppliers}
    return {
        "sku_id": sku_id,
        "required_quantity": quantity,
        "required_date": required_date or request.app.state.clock.day(4),
        "candidates": [
            {**x.__dict__, "supplier_name": names.get(x.supplier_id)} for x in result
        ],
    }


def _risks(request: Request):
    with request.app.state.db.sql.connect() as db:
        persisted = [dict(x) for x in db.execute(text("SELECT * FROM risk_alerts WHERE status='ACTIVE' ORDER BY score DESC, sku_id, warehouse_id")).mappings().all()]
        if persisted:
            return persisted
        snapshots = rows(db, "inventory_snapshots")
        policies = {
            (x["sku_id"], x["warehouse_id"]): x["safety_stock"]
            for x in rows(db, "inventory_policies")
        }
        demand = rows(db, "demand_records")
        shipments = rows(db, "shipments")
        lines = {x["po_line_id"]: x for x in rows(db, "purchase_order_lines")}
        version = db.execute(
            text(
                "SELECT coalesce(max(version),0) FROM operational_state WHERE status='CURRENT'"
            )
        ).scalar_one()
    results = []
    for snapshot in snapshots:
        sku, warehouse = snapshot["sku_id"], snapshot["warehouse_id"]
        demand_rows = [
            x
            for x in demand
            if x["sku_id"] == sku
            and x["warehouse_id"] == warehouse
            and x["demand_type"] == "PLANNED"
        ]
        receipts = []
        delayed = False
        for shipment in shipments:
            line = lines[shipment["po_line_id"]]
            if (
                line["sku_id"] == sku
                and line["warehouse_id"] == warehouse
                and shipment["status"] != "DELIVERED"
            ):
                receipts.append(
                    {
                        "date": shipment["current_eta"],
                        "quantity": shipment["shipped_qty"],
                        "reference": shipment["shipment_id"],
                    }
                )
                delayed = delayed or shipment["current_eta"] > shipment["original_eta"]
        projection_result = project_inventory(
            start_date=request.app.state.clock.effective_date,
            available_inventory=snapshot["on_hand"] - snapshot["reserved"],
            safety_stock=policies[(sku, warehouse)],
            demand=demand_rows,
            receipts=receipts,
            horizon=30,
        )
        results.append(
            score_risk(
                supplier_id=None,
                sku_id=sku,
                warehouse_id=warehouse,
                projection=projection_result,
                delayed_supply=delayed,
                has_alternative=True,
                otif_percent=None,
                otif_sample=0,
                horizon=30,
                operational_version=version,
                calculated_at=request.app.state.clock.effective_at,
            ).__dict__
        )
    return sorted(results, key=lambda x: (-x["score"], x["sku_id"], x["warehouse_id"]))


@router.get("/risks")
def risks(request: Request):
    with request.app.state.db.sql.connect() as db:
        freshness = freshness_metadata(db, request.app.state.clock.effective_date)
        items = [dict(x) for x in db.execute(text("SELECT * FROM risk_alerts WHERE status='ACTIVE' ORDER BY score DESC, risk_id")).mappings()]
    return {
        "items": items,
        **freshness,
    }


@router.get("/risks/{risk_id}")
def risk(request: Request, risk_id: str):
    with request.app.state.db.sql.connect() as db:
        item = db.execute(text("SELECT * FROM risk_alerts WHERE risk_id=:id AND status='ACTIVE'"), {"id": risk_id}).mappings().one_or_none()
        freshness = freshness_metadata(db, request.app.state.clock.effective_date)
    if item is None:
        raise HTTPException(404, "Risk not found")
    return {**dict(item), **freshness}


@router.get("/invoices/discrepancies")
def discrepancies(request: Request):
    with request.app.state.db.sql.connect() as db:
        result = match_invoices(
            rows(db, "invoices"),
            rows(db, "invoice_lines"),
            rows(db, "purchase_orders"),
            rows(db, "purchase_order_lines"),
            rows(db, "goods_receipts"),
        )
        return [x for x in result if x["classification"] != "MATCHED"]


@router.get("/invoice-workspace")
def invoices(request: Request, page: int = 1, page_size: int = 15, status: str | None = None):
    with request.app.state.db.sql.connect() as db:
        invoice_rows = rows(db, "invoices")
        line_rows = rows(db, "invoice_lines")
        matches = match_invoices(invoice_rows, line_rows, rows(db, "purchase_orders"), rows(db, "purchase_order_lines"), rows(db, "goods_receipts"))
        totals = dict(db.execute(text("SELECT invoice_id, sum(invoiced_qty * unit_price + tax_amount) FROM invoice_lines GROUP BY invoice_id")).all())
        suppliers = {x["supplier_id"]: x["name"] for x in rows(db, "suppliers")}
    by_id = {x["invoice_id"]: x for x in matches}
    items = []
    for invoice in invoice_rows:
        match = by_id[invoice["invoice_id"]]
        item = {**invoice, **match, "supplier_name": suppliers.get(invoice["supplier_id"]), "invoice_amount": totals.get(invoice["invoice_id"])}
        if status and item["classification"] != status:
            continue
        items.append(item)
    start = max(0, (page - 1) * page_size)
    return {"items": items[start : start + page_size], "total": len(items), "page": page, "page_size": page_size}


@router.get("/invoices/{invoice_id}/matching")
def invoice_matching(request: Request, invoice_id: str):
    with request.app.state.db.sql.connect() as db:
        invoices = rows(db, "invoices")
        invoice_lines = rows(db, "invoice_lines")
        po_lines = rows(db, "purchase_order_lines")
        receipts = rows(db, "goods_receipts")
        result = match_invoices(
            invoices,
            invoice_lines,
            rows(db, "purchase_orders"),
            po_lines,
            receipts,
        )
    item = next((x for x in result if x["invoice_id"] == invoice_id), None)
    if item is None:
        raise HTTPException(404, "Invoice not found")
    lines = {x["po_line_id"]: x for x in po_lines}
    receipt_totals: dict[str, int] = {}
    receipt_ids: dict[str, list[str]] = {}
    for receipt in receipts:
        key = receipt["po_line_id"]
        receipt_totals[key] = receipt_totals.get(key, 0) + receipt["received_qty"]
        receipt_ids.setdefault(key, []).append(receipt["receipt_id"])
    evidence = []
    for invoice_line in invoice_lines:
        if invoice_line["invoice_id"] != invoice_id:
            continue
        po_line = lines[invoice_line["po_line_id"]]
        evidence.append({
            "po_id": po_line["po_id"],
            "po_line_id": po_line["po_line_id"],
            "ordered_qty": po_line["ordered_qty"],
            "received_qty": receipt_totals.get(po_line["po_line_id"], 0),
            "invoiced_qty": invoice_line["invoiced_qty"],
            "price_delta": invoice_line["unit_price"] - po_line["unit_price"],
            "receipts": ", ".join(receipt_ids.get(po_line["po_line_id"], [])) or "None",
        })
    return {**item, "evidence": evidence}


@router.get("/inventory/projection")
def projection(
    request: Request,
    sku_id: str,
    warehouse_id: str,
    horizon: int = 30,
    effective_date: date | None = None,
):
    with request.app.state.db.sql.connect() as db:
        snapshot = db.execute(
            text(
                "SELECT on_hand-reserved available FROM inventory_snapshots WHERE sku_id=:sku AND warehouse_id=:warehouse"
            ),
            {"sku": sku_id, "warehouse": warehouse_id},
        ).scalar_one_or_none()
        policy = db.execute(
            text(
                "SELECT safety_stock FROM inventory_policies WHERE sku_id=:sku AND warehouse_id=:warehouse"
            ),
            {"sku": sku_id, "warehouse": warehouse_id},
        ).scalar_one_or_none()
        if snapshot is None or policy is None:
            raise HTTPException(404, "SKU or warehouse not found")
        start = effective_date or request.app.state.clock.effective_date
        demand = [
            dict(x)
            for x in db.execute(
                text(
                    "SELECT demand_id,demand_date,quantity FROM demand_records WHERE sku_id=:sku AND warehouse_id=:warehouse AND demand_type='PLANNED' AND demand_date>=:start ORDER BY demand_date LIMIT :horizon"
                ),
                {
                    "sku": sku_id,
                    "warehouse": warehouse_id,
                    "start": start,
                    "horizon": horizon,
                },
            )
            .mappings()
            .all()
        ]
        receipts = [
            dict(x)
            for x in db.execute(
                text(
                    "SELECT s.current_eta date, s.shipped_qty-coalesce(r.received,0) quantity, s.shipment_id reference FROM shipments s JOIN purchase_order_lines l USING(po_line_id) LEFT JOIN (SELECT shipment_id,sum(received_qty) received FROM goods_receipts GROUP BY shipment_id) r USING(shipment_id) WHERE l.sku_id=:sku AND l.warehouse_id=:warehouse AND s.status<>'DELIVERED' AND s.current_eta>=:start"
                ),
                {"sku": sku_id, "warehouse": warehouse_id, "start": start},
            )
            .mappings()
            .all()
        ]
        result = project_inventory(
            start_date=start,
            available_inventory=snapshot,
            safety_stock=policy,
            demand=demand,
            receipts=receipts,
            horizon=horizon,
        )
        available_dates = {x["demand_date"] for x in demand}
        expected_dates = {start + timedelta(days=offset) for offset in range(1, horizon)}
        missing_dates = sorted(expected_dates - available_dates)
        return {
            "sku_id": sku_id,
            "warehouse_id": warehouse_id,
            "effective_business_date": start,
            "horizon": horizon,
            "first_shortage_date": result.first_shortage_date,
            "first_safety_stock_breach_date": result.first_safety_stock_breach_date,
            "maximum_shortage": result.maximum_shortage,
            "shortage_days": result.shortage_days,
            "requested_horizon": horizon,
            "available_demand_coverage_days": len(available_dates),
            "missing_demand_dates": missing_dates,
            "completeness": "COMPLETE" if not missing_dates else "INCOMPLETE",
            "assumptions": ["Planned demand is used where available. Missing demand dates are disclosed and are not treated as zero."],
            "days": [x.__dict__ for x in result.days],
        }


@router.post("/simulate")
def simulate(request: Request, payload: dict):
    allowed = {"SHIPMENT_DELAYED", "SUPPLIER_OUTAGE", "DEMAND_INCREASE", "ALTERNATIVE_RECEIPT", "COMBINED", "SIGNATURE"}
    if payload.get("scenario_type") not in allowed:
        raise HTTPException(422, "Unsupported scenario type")
    with request.app.state.db.sql.connect() as db:
        sku = payload.get("sku_id", "SKU023")
        warehouse = payload.get("warehouse_id", "WH001")
        snapshot = db.execute(text("SELECT on_hand-reserved FROM inventory_snapshots WHERE sku_id=:sku AND warehouse_id=:warehouse"), {"sku": sku, "warehouse": warehouse}).scalar_one_or_none()
        safety_stock = db.execute(text("SELECT safety_stock FROM inventory_policies WHERE sku_id=:sku AND warehouse_id=:warehouse"), {"sku": sku, "warehouse": warehouse}).scalar_one_or_none()
        if snapshot is None or safety_stock is None:
            raise HTTPException(422, "Unknown SKU or warehouse")
        demand = [dict(x) for x in db.execute(text("SELECT demand_id,demand_date,quantity FROM demand_records WHERE sku_id=:sku AND warehouse_id=:warehouse AND demand_type='PLANNED' AND demand_date>=:start ORDER BY demand_date LIMIT :horizon"), {"sku": sku, "warehouse": warehouse, "start": request.app.state.clock.effective_date, "horizon": int(payload.get("horizon", 9))}).mappings().all()]
        scenario_type = payload["scenario_type"]
        receipt_sql = "SELECT s.current_eta date,s.shipped_qty-coalesce(r.received,0) quantity,s.shipment_id reference,o.supplier_id FROM shipments s JOIN purchase_order_lines l USING(po_line_id) JOIN purchase_orders o USING(po_id) LEFT JOIN (SELECT shipment_id,sum(received_qty) received FROM goods_receipts GROUP BY shipment_id) r USING(shipment_id) WHERE l.sku_id=:sku AND l.warehouse_id=:warehouse AND s.status<>'DELIVERED' AND s.current_eta>=:start"
        if scenario_type == "SIGNATURE":
            receipt_sql += " AND o.supplier_id='S014'"
        receipt_sql += " ORDER BY s.current_eta LIMIT 1" if scenario_type == "SIGNATURE" else " ORDER BY s.current_eta LIMIT 20"
        receipts = [dict(x) for x in db.execute(text(receipt_sql), {"sku": sku, "warehouse": warehouse, "start": request.app.state.clock.effective_date}).mappings().all()]
        if not receipts:
            raise HTTPException(422, "No applicable incoming shipment for scenario")
        result = simulate_scenario(start_date=request.app.state.clock.effective_date, available_inventory=int(snapshot), safety_stock=int(safety_stock), demand=demand, receipts=receipts, scenario_type=scenario_type, horizon=int(payload.get("horizon", 9)), delay_days=int(payload.get("delay_days", 5 if scenario_type == "SIGNATURE" else 0)), demand_multiplier=int(payload.get("demand_multiplier", 1)), alternative_receipt_quantity=int(payload.get("alternative_receipt_quantity", 30 if scenario_type == "SIGNATURE" else 0)), alternative_receipt_day=int(payload.get("alternative_receipt_day", 4)), outage_supplier_id=payload.get("supplier_id", "S014"))
        version = db.execute(text("SELECT coalesce(max(version),0) FROM operational_state WHERE status='CURRENT'")).scalar_one()
    return {
        "simulation_id": f"SIM-{uuid4().hex[:12]}",
        "scenario_type": payload.get("scenario_type"),
        "parameters": payload,
        "result": result,
        "baseline_version": int(version),
        "canonical_state_changed": False,
        "hypothetical": True,
    }


@router.post("/events")
def create_event(request: Request, payload: dict, x_admin_token: str | None = Header(default=None)):
    require_admin(request, x_admin_token)
    event_id = payload.get("event_id") or f"EV2-{uuid4().hex[:12]}"
    try:
        with request.app.state.db.sql.begin() as db:
            return apply_event(
                db,
                event_id=event_id,
                event_type=payload["event_type"],
                target_entity=payload.get("target_entity", ""),
                payload=payload.get("payload", {}),
                occurred_at=datetime.fromisoformat(
                    payload.get(
                        "occurred_at", request.app.state.clock.effective_at.isoformat()
                    )
                ),
                graph_projection_id=request.app.state.settings.neo4j_projection_id,
            )
    except (KeyError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/events/{event_id}")
def get_event(request: Request, event_id: str):
    with request.app.state.db.sql.connect() as db:
        result = (
            db.execute(
                text("SELECT * FROM phase2_events WHERE event_id=:id"), {"id": event_id}
            )
            .mappings()
            .one_or_none()
        )
    if result is None:
        raise HTTPException(404, "Event not found")
    return result


@router.post("/worker/run")
def run_worker(request: Request, x_admin_token: str | None = Header(default=None)):
    require_admin(request, x_admin_token)
    return process_outbox(request.app.state.db.sql, graph_driver=request.app.state.db.graph,
                          graph_settings=request.app.state.settings)


@router.get("/jobs/{job_id}")
def job_status(request: Request, job_id: str):
    with request.app.state.db.sql.connect() as db:
        result = db.execute(text("SELECT * FROM phase2_outbox WHERE job_id=:job"), {"job": job_id}).mappings().one_or_none()
    if result is None:
        raise HTTPException(404, "Job not found")
    return result
