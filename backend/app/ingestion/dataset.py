"""Install, validate and inspect the immutable synthetic dataset."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, create_engine, func, select, text

from app.config import Settings
from app.db.models.enterprise import dataset_manifests, metadata
from app.ingestion.enterprise import GENERATOR, VERSION, Rows, generate

FIXTURES = Path(__file__).resolve().parents[3] / "data/fixtures"
NON_BASELINE_TABLES = {
    "operational_state",
    "risk_alerts",
    "simulation_runs",
    "phase2_events",
    "phase2_outbox",
}
MUTABLE_CANONICAL_TABLES = {
    "suppliers", "shipments", "goods_receipts", "inventory_ledger",
    "inventory_snapshots", "inventory_reservations", "demand_records",
    "business_events", "projection_sync_state",
}


def canonical(value: Any) -> str:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, Decimal):
        return format(value, ".2f")
    return str(value)


def digest(rows: Rows) -> str:
    result = hashlib.sha256()
    for name in sorted(rows):
        if name == "dataset_manifests" or name in NON_BASELINE_TABLES:
            continue
        result.update(name.encode())
        keys = [c.name for c in metadata.tables[name].primary_key]
        for row in sorted(rows[name], key=lambda row: tuple(row[k] for k in keys)):
            result.update(
                json.dumps(
                    row, sort_keys=True, default=canonical, separators=(",", ":")
                ).encode()
            )
            result.update(b"\n")
    return result.hexdigest()


def counts(db: Connection) -> dict[str, int]:
    return {
        t.name: int(db.scalar(select(func.count()).select_from(t)) or 0)
        for t in metadata.sorted_tables
    }


# Each query returns offending records. Running inside the seed transaction makes
# relational validation and publishing the manifest one atomic operation.
CHECKS = {
    "approved sourcing": """SELECT l.po_line_id FROM purchase_order_lines l JOIN purchase_orders p USING(po_id)
 LEFT JOIN supplier_products s ON (s.supplier_id,s.sku_id)=(p.supplier_id,l.sku_id)
 WHERE s.approved IS DISTINCT FROM true OR p.order_date NOT BETWEEN s.valid_from AND s.valid_until OR l.due_date<p.order_date""",
    "shipment quantities": """SELECT l.po_line_id FROM purchase_order_lines l JOIN shipments s USING(po_line_id)
 GROUP BY l.po_line_id HAVING sum(s.shipped_qty)>max(l.ordered_qty)""",
    "chronology": """SELECT s.shipment_id FROM shipments s JOIN purchase_order_lines l USING(po_line_id) JOIN purchase_orders p USING(po_id)
 LEFT JOIN goods_receipts r USING(shipment_id) WHERE s.dispatch_date<p.order_date OR r.po_line_id<>l.po_line_id
 OR (r.received_at AT TIME ZONE 'Asia/Kolkata')::date<s.dispatch_date""",
    "receipt quantities": """SELECT shipment_id FROM goods_receipts JOIN shipments USING(shipment_id)
 GROUP BY shipment_id HAVING sum(received_qty)>max(shipped_qty)""",
    "receipt ledger": """SELECT r.receipt_id FROM goods_receipts r JOIN purchase_order_lines l USING(po_line_id)
 LEFT JOIN inventory_ledger m ON m.source_reference=r.receipt_id AND m.movement_type='RECEIPT'
 WHERE (m.quantity_delta,m.sku_id,m.warehouse_id,m.occurred_at) IS DISTINCT FROM (r.received_qty,l.sku_id,l.warehouse_id,r.received_at)""",
    "physical balances": """SELECT * FROM (SELECT sum(quantity_delta) OVER(PARTITION BY sku_id,warehouse_id
 ORDER BY occurred_at,ledger_id) balance FROM inventory_ledger) q WHERE balance<0""",
    "snapshots": """WITH m AS (SELECT sku_id,warehouse_id,sum(quantity_delta) qty FROM inventory_ledger GROUP BY 1,2),
 r AS (SELECT sku_id,warehouse_id,sum(quantity) qty FROM inventory_reservations WHERE status='ACTIVE' GROUP BY 1,2)
 SELECT p.sku_id FROM inventory_policies p LEFT JOIN inventory_snapshots s USING(sku_id,warehouse_id)
 LEFT JOIN m USING(sku_id,warehouse_id) LEFT JOIN r USING(sku_id,warehouse_id)
 WHERE s.on_hand IS DISTINCT FROM m.qty OR s.reserved IS DISTINCT FROM coalesce(r.qty,0)""",
    "assembly direction": """SELECT parent_sku FROM bill_of_materials b JOIN products p ON p.sku_id=b.parent_sku
 JOIN products c ON c.sku_id=b.component_sku WHERE p.product_type<>'FINISHED_PRODUCT' OR c.product_type<>'COMPONENT'""",
    "invoice matching": """SELECT i.invoice_id FROM invoices i JOIN invoice_lines il USING(invoice_id)
 JOIN purchase_order_lines l USING(po_line_id) JOIN purchase_orders p USING(po_id)
 WHERE i.supplier_id<>p.supplier_id OR i.invoice_date<p.order_date OR il.unit_price<>l.unit_price""",
    "invoiced quantities": """SELECT po_line_id FROM invoice_lines GROUP BY po_line_id HAVING sum(invoiced_qty)>
 (SELECT coalesce(sum(received_qty),0) FROM goods_receipts r WHERE r.po_line_id=invoice_lines.po_line_id)""",
}


def fixtures(db: Connection, reference) -> dict:
    def one(sql: str):
        return db.execute(text(sql)).scalar_one()

    available = one(
        "SELECT on_hand-reserved FROM inventory_snapshots WHERE sku_id='SKU023' AND warehouse_id='WH001'"
    )
    demand = one("""SELECT sum(quantity) FROM demand_records WHERE sku_id='SKU023' AND warehouse_id='WH001'
        AND demand_type='PLANNED' AND demand_date <= (SELECT min(demand_date)+4 FROM demand_records WHERE demand_type='PLANNED')""")
    incoming = db.execute(
        text("""SELECT shipped_qty,current_eta,p.supplier_id FROM shipments s JOIN purchase_order_lines l USING(po_line_id)
        JOIN purchase_orders p USING(po_id) WHERE l.sku_id='SKU023' AND warehouse_id='WH001' AND s.status='IN_TRANSIT'""")
    ).one()
    capacity = one(
        "SELECT available_capacity FROM supplier_products WHERE supplier_id='S021' AND sku_id='SKU023' AND approved"
    )
    if (
        available,
        demand,
        incoming.shipped_qty,
        (incoming.current_eta - reference).days,
        incoming.supplier_id,
    ) != (40, 50, 60, 3, "S014") or capacity < 30:
        raise ValueError("Signature scenario differs from its baseline")
    return {"signature": "arbor-chair-delay", "anomalies": "anomalies.json"}


def validate(db: Connection, seed: int, reference) -> dict:
    for label, sql in CHECKS.items():
        if db.execute(text(sql)).first() is not None:
            raise ValueError(f"Integrity failure: {label}")
    actual: Rows = {
        t.name: [dict(row) for row in db.execute(t.select()).mappings()]
        for t in metadata.sorted_tables
        if t.name != "dataset_manifests" and t.name not in NON_BASELINE_TABLES
    }
    # Ingested PDFs have a separate manifest. Only the original enterprise
    # document rows participate in replay of the Phase 1 seed.
    if db.scalar(text("SELECT to_regclass('document_versions') IS NOT NULL")):
        managed = set(db.scalars(text("SELECT document_id FROM document_versions")))
        actual["documents"] = [row for row in actual["documents"] if row["document_id"] not in managed]
    operational_checksum = digest(actual)
    generated = generate(seed, reference)
    immutable_actual = {k: v for k, v in actual.items() if k not in MUTABLE_CANONICAL_TABLES}
    immutable_generated = {k: v for k, v in generated.items() if k not in MUTABLE_CANONICAL_TABLES}
    if digest(immutable_actual) != digest(immutable_generated):
        raise ValueError("Immutable baseline records differ from the reproducible fixture")
    baseline_checksum = digest(generated)
    return {
        "checksum": baseline_checksum,
        "operational_checksum": operational_checksum,
        "checks": list(CHECKS),
        "scenarios": fixtures(db, reference),
    }


def run(command: str, settings: Settings) -> dict:
    write = command == "seed"
    if write and (
        settings.app_env not in {"development", "test"}
        or settings.postgres_host not in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("Seeding requires a local development or test database")
    engine = create_engine(settings.database_url)
    try:
        with engine.begin() as db:
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            if write:
                db.execute(
                    text("LOCK TABLE dataset_manifests IN SHARE ROW EXCLUSIVE MODE")
                )
            manifest = db.execute(dataset_manifests.select()).mappings().one_or_none()
            if command == "summary":
                return {
                    "manifest": dict(manifest) if manifest else None,
                    "counts": counts(db),
                }
            if manifest and (
                manifest["random_seed"],
                manifest["reference_date"],
                manifest["dataset_version"],
            ) != (settings.dataset_seed, settings.dataset_reference_date, VERSION):
                raise ValueError(
                    "Different dataset already installed; use a separate local database"
                )
            if not manifest and not write:
                raise ValueError("Seed the database first")
            if not manifest:
                if any(counts(db).values()):
                    raise ValueError("Seed requires empty canonical tables")
                rows = generate(settings.dataset_seed, settings.dataset_reference_date)
                for table in metadata.sorted_tables:
                    records = rows[table.name]
                    for start in range(0, len(records), 500):
                        db.execute(table.insert().values(records[start : start + 500]))
            result = validate(
                db, settings.dataset_seed, settings.dataset_reference_date
            )
            if manifest:
                if manifest["checksum"] != result["checksum"]:
                    raise ValueError("Manifest checksum mismatch")
                return dict(manifest)
            sizes = counts(db)
            sizes["dataset_manifests"] = 1
            new = dict(
                dataset_version=VERSION,
                generator_version=GENERATOR,
                random_seed=settings.dataset_seed,
                reference_date=settings.dataset_reference_date,
                source_type="SYNTHETIC",
                configuration={
                    "historical_days": 90,
                    "planned_days": 30,
                    "timezone": "Asia/Kolkata",
                    "currency": "INR",
                },
                record_counts=sizes,
                checksum=result["checksum"],
                validation={"passed": result["checks"]},
                scenarios=result["scenarios"],
            )
            db.execute(dataset_manifests.insert().values(**new))
            return new
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["seed", "validate", "summary"])
    print(
        json.dumps(
            run(parser.parse_args().command, Settings()), indent=2, default=canonical
        )
    )
