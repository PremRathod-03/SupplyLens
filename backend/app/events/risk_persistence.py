import json
from datetime import datetime

from sqlalchemy import text

from app.domain.inventory import project_inventory
from app.domain.risk_engine import score_risk


def persist_risk_projections(db, *, version: int, effective_at: datetime) -> int:
    snapshots = db.execute(text("SELECT * FROM inventory_snapshots")).mappings().all()
    policies = {(r["sku_id"], r["warehouse_id"]): r["safety_stock"] for r in db.execute(text("SELECT * FROM inventory_policies")).mappings()}
    demands = db.execute(text("SELECT demand_id,demand_date,quantity,sku_id,warehouse_id FROM demand_records WHERE demand_type='PLANNED'")).mappings().all()
    lines = {r["po_line_id"]: r for r in db.execute(text("SELECT * FROM purchase_order_lines")).mappings()}
    shipments = db.execute(text("SELECT * FROM shipments WHERE status <> 'DELIVERED'")).mappings().all()
    for snap in snapshots:
        key = (snap["sku_id"], snap["warehouse_id"])
        demand = [dict(r) for r in demands if (r["sku_id"], r["warehouse_id"]) == key]
        receipts = []
        delayed = False
        for shipment in shipments:
            line = lines[shipment["po_line_id"]]
            if (line["sku_id"], line["warehouse_id"]) == key:
                receipts.append({"date": shipment["current_eta"], "quantity": shipment["shipped_qty"], "reference": shipment["shipment_id"]})
                delayed = delayed or shipment["current_eta"] > shipment["original_eta"]
        projection = project_inventory(start_date=effective_at.date(), available_inventory=snap["on_hand"] - snap["reserved"], safety_stock=policies[key], demand=demand, receipts=receipts, horizon=30)
        risk = score_risk(supplier_id=None, sku_id=key[0], warehouse_id=key[1], projection=projection, delayed_supply=delayed, has_alternative=True, otif_percent=None, otif_sample=0, horizon=30, operational_version=version, calculated_at=effective_at)
        db.execute(text("""INSERT INTO risk_alerts(risk_id,supplier_id,sku_id,warehouse_id,score,severity,conditions,operational_version,status,first_detected_at,last_evaluated_at,first_shortage_date,effective_business_date)
            VALUES (:id,NULL,:sku,:warehouse,:score,:severity,:conditions,:version,'ACTIVE',:at,:at,:shortage,:business)
            ON CONFLICT (risk_id) DO UPDATE SET score=excluded.score,severity=excluded.severity,conditions=excluded.conditions,operational_version=excluded.operational_version,status='ACTIVE',last_evaluated_at=excluded.last_evaluated_at,first_shortage_date=excluded.first_shortage_date,effective_business_date=excluded.effective_business_date"""), {"id": risk.risk_id, "sku": key[0], "warehouse": key[1], "score": risk.score, "severity": risk.severity, "conditions": json.dumps(risk.conditions), "version": version, "at": effective_at, "shortage": risk.first_shortage_date, "business": effective_at.date()})
    return len(snapshots)
