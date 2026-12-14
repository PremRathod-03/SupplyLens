import json
from datetime import datetime
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import text

SUPPORTED = {
    "SHIPMENT_DELAYED",
    "SUPPLIER_OUTAGE",
    "SUPPLIER_RECOVERED",
    "DEMAND_SPIKE",
    "PARTIAL_RECEIPT",
    "GOODS_RECEIVED",
}


def ensure_operational_state(db, now: datetime) -> int:
    row = db.execute(
        text(
            "SELECT version FROM operational_state WHERE status='CURRENT' ORDER BY version DESC LIMIT 1"
        )
    ).scalar_one_or_none()
    if row is not None:
        return int(row)
    checksum = (
        db.execute(
            text(
                "SELECT checksum FROM dataset_manifests ORDER BY dataset_version LIMIT 1"
            )
        ).scalar_one_or_none()
        or "unseeded"
    )
    db.execute(
        text(
            "INSERT INTO operational_state(state_id,version,baseline_checksum,effective_at,status) VALUES ('OPS-000000',0,:checksum,:now,'CURRENT') ON CONFLICT DO NOTHING"
        ),
        {"checksum": checksum, "now": now},
    )
    return 0


def apply_event(
    db,
    *,
    event_id: str,
    event_type: str,
    target_entity: str,
    payload: dict,
    occurred_at: datetime,
    source: str = "local",
    graph_projection_id: str = "supplylens-main",
) -> dict:
    if event_type not in SUPPORTED:
        raise ValueError("Unsupported event type")
    now = datetime.now(occurred_at.tzinfo)
    existing = db.execute(
        text("SELECT payload FROM phase2_events WHERE event_id=:id"),
        {"id": event_id},
    ).scalar_one_or_none()
    if existing is not None:
        if (json.loads(existing) if isinstance(existing, str) else existing) != payload:
            raise ValueError("Conflicting duplicate event payload")
        return {"event_id": event_id, "status": "DUPLICATE"}
    version = ensure_operational_state(db, now) + 1
    if event_type == "SHIPMENT_DELAYED":
        shipment_id = payload.get("shipment_id")
        delay_days = int(payload.get("delay_days", 0))
        if delay_days < 1:
            raise ValueError("delay_days must be positive")
        row = (
            db.execute(
                text(
                    "SELECT current_eta FROM shipments WHERE shipment_id=:id FOR UPDATE"
                ),
                {"id": shipment_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise ValueError("Unknown shipment")
        db.execute(
            text(
                "UPDATE shipments SET current_eta=current_eta + (:days || ' days')::interval WHERE shipment_id=:id"
            ),
            {"id": shipment_id, "days": delay_days},
        )
    elif event_type == "SUPPLIER_OUTAGE":
        if (
            db.execute(
                text("SELECT 1 FROM suppliers WHERE supplier_id=:id"),
                {"id": target_entity},
            ).scalar_one_or_none()
            is None
        ):
            raise ValueError("Unknown supplier")
        db.execute(text("UPDATE suppliers SET status='INACTIVE' WHERE supplier_id=:id"), {"id": target_entity})
    elif event_type == "SUPPLIER_RECOVERED":
        if db.execute(text("SELECT 1 FROM suppliers WHERE supplier_id=:id"), {"id": target_entity}).scalar_one_or_none() is None:
            raise ValueError("Unknown supplier")
        db.execute(text("UPDATE suppliers SET status='ACTIVE' WHERE supplier_id=:id"), {"id": target_entity})
    elif event_type == "DEMAND_SPIKE":
        multiplier = int(payload.get("multiplier", 0))
        if multiplier < 1:
            raise ValueError("multiplier must be positive")
        changed = db.execute(text("UPDATE demand_records SET quantity=quantity*:multiplier WHERE sku_id=:sku AND warehouse_id=:warehouse AND demand_type='PLANNED' AND demand_date BETWEEN :start AND :end"), {"multiplier": multiplier, "sku": payload.get("sku_id"), "warehouse": payload.get("warehouse_id"), "start": payload.get("start_date"), "end": payload.get("end_date")}).rowcount
        if not changed:
            raise ValueError("Demand spike target has no planned demand")
    elif event_type in {"PARTIAL_RECEIPT", "GOODS_RECEIVED"}:
        shipment_id = payload.get("shipment_id")
        quantity = int(payload.get("quantity", 0))
        shipment = db.execute(text("SELECT s.shipped_qty,l.po_line_id,l.sku_id,l.warehouse_id FROM shipments s JOIN purchase_order_lines l USING(po_line_id) WHERE s.shipment_id=:id FOR UPDATE"), {"id": shipment_id}).mappings().one_or_none()
        if shipment is None or quantity <= 0:
            raise ValueError("Invalid receipt target or quantity")
        received = db.execute(text("SELECT coalesce(sum(received_qty),0) FROM goods_receipts WHERE shipment_id=:id"), {"id": shipment_id}).scalar_one()
        if received + quantity > shipment["shipped_qty"]:
            raise ValueError("Receipt exceeds shipment quantity")
        receipt_id = f"GR2-{event_id}"
        business_event_id = f"B2-{event_id}"
        db.execute(text("INSERT INTO business_events(event_id,event_type,source_reference,occurred_at) VALUES (:id,:type,:source,:occurred)"), {"id": business_event_id, "type": event_type, "source": event_id, "occurred": occurred_at})
        db.execute(text("INSERT INTO goods_receipts(receipt_id,shipment_id,po_line_id,received_qty,received_at,status) VALUES (:receipt,:shipment,:line,:quantity,:occurred,'POSTED')"), {"receipt": receipt_id, "shipment": shipment_id, "line": shipment["po_line_id"], "quantity": quantity, "occurred": occurred_at})
        db.execute(text("INSERT INTO inventory_ledger(ledger_id,sku_id,warehouse_id,quantity_delta,movement_type,source_reference,event_id,occurred_at) VALUES (:ledger,:sku,:warehouse,:quantity,'RECEIPT',:receipt,:business_event,:occurred)"), {"ledger": f"MV2-{event_id}", "sku": shipment["sku_id"], "warehouse": shipment["warehouse_id"], "quantity": quantity, "receipt": receipt_id, "business_event": business_event_id, "occurred": occurred_at})
        db.execute(text("UPDATE shipments SET status=:status WHERE shipment_id=:id"), {"status": "DELIVERED" if received + quantity == shipment["shipped_qty"] else "PARTIAL", "id": shipment_id})
    db.execute(
        text("INSERT INTO business_events(event_id,event_type,source_reference,occurred_at) VALUES (:business_id,:type,:source,:occurred) ON CONFLICT DO NOTHING"),
        {"business_id": f"B2-{event_id}", "type": event_type, "source": event_id, "occurred": occurred_at},
    )
    db.execute(
        text(
            "INSERT INTO phase2_events(event_id,event_type,schema_version,source,target_entity,payload,occurred_at,ingested_at,status,operational_version) VALUES (:id,:type,1,:source,:target,:payload,:occurred,:ingested,'APPLIED',:version)"
        ),
        {
            "id": event_id,
            "type": event_type,
            "source": source,
            "target": target_entity,
            "payload": json.dumps(payload),
            "occurred": occurred_at,
            "ingested": now,
            "version": version,
        },
    )
    db.execute(
        text("UPDATE operational_state SET status='SUPERSEDED' WHERE status='CURRENT'")
    )
    db.execute(
        text(
            "INSERT INTO operational_state(state_id,version,baseline_checksum,effective_at,status) SELECT :id,:version,baseline_checksum,:now,'CURRENT' FROM operational_state ORDER BY version DESC LIMIT 1"
        ),
        {"id": f"OPS-{version:06}", "version": version, "now": now},
    )
    job = f"JOB-{uuid4().hex[:12]}"
    db.execute(
        text(
            "INSERT INTO phase2_outbox(job_id,event_id,status,attempts,available_at) VALUES (:job,:event,'PENDING',0,:now)"
        ),
        {"job": job, "event": event_id, "now": now},
    )
    dataset_version = db.execute(
        text("SELECT max(dataset_version) FROM dataset_manifests")
    ).scalar_one_or_none()
    if dataset_version is not None:
        db.execute(text("""
            INSERT INTO graph_projection_outbox(
                job_id,projection,event_id,requested_dataset_version,requested_operational_version,
                status,attempts,max_attempts,available_at)
            VALUES(:job,:projection,:event,:dataset,:version,'PENDING',0,5,:now)
            ON CONFLICT(projection,event_id) DO NOTHING
        """), {
            "job": f"GRAPH-{sha256(graph_projection_id.encode()).hexdigest()[:8]}-{event_id}",
            "projection": graph_projection_id, "event": event_id,
            "dataset": str(dataset_version), "version": version, "now": now,
        })
    return {
        "event_id": event_id,
        "status": "APPLIED",
        "operational_version": version,
        "job_id": job,
    }
