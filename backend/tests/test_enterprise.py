import json
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.db.models.enterprise import metadata
from app.domain.lifecycle import transition
from app.ingestion.dataset import FIXTURES, digest, run
from app.ingestion.enterprise import REFERENCE, generate
from app.main import create_app


def test_reproducible():
    baseline = generate()
    checksum = digest(baseline)
    assert checksum == digest(generate())
    assert checksum != digest(generate(7, REFERENCE + timedelta(days=5)))
    assert len(baseline["purchase_order_lines"]) == 1000
    assert sum(x["product_type"] == "COMPONENT" for x in baseline["products"]) == 25
    for kind, days in [("HISTORICAL", 90), ("PLANNED", 30)]:
        assert (
            len(
                {
                    x["demand_date"]
                    for x in baseline["demand_records"]
                    if x["demand_type"] == kind
                }
            )
            == days
        )


def test_scenario_and_anomalies():
    data = generate()
    fixture = json.loads((FIXTURES / "arbor-chair-delay.json").read_text())
    expected = fixture["expected"]
    balance = next(
        s["on_hand"] - s["reserved"]
        for s in data["inventory_snapshots"]
        if (s["sku_id"], s["warehouse_id"]) == ("SKU023", "WH001")
    )
    usage = [
        r["quantity"]
        for r in data["demand_records"]
        if (r["sku_id"], r["warehouse_id"], r["demand_type"])
        == ("SKU023", "WH001", "PLANNED")
    ]
    assert usage == [10] * 30
    shipment = data["shipments"][0]
    assert shipment["current_eta"] == REFERENCE + timedelta(days=3)
    assert (
        balance - sum(usage[:5]) + shipment["shipped_qty"] == expected["baseline_day_5"]
    )
    assert balance - sum(usage[:5]) == expected["delayed_day_5"]
    assert (
        next(d for d in range(1, 8) if balance - sum(usage[:d]) < 0)
        == expected["first_shortage_day"]
    )
    assert (
        balance - sum(usage[:5]) + fixture["counterfactual"]["alternative_receipt"]
        == expected["alternative_day_5"]
    )
    labels = {
        r["classification"]: r
        for r in json.loads((FIXTURES / "anomalies.json").read_text())
    }
    assert len(labels) == 9

    def record(label, table, key):
        return next(r for r in data[table] if r[key] == labels[label]["entity"])

    late = record("DELAYED_SHIPMENT", "shipments", "shipment_id")
    assert late["current_eta"] > late["original_eta"]
    partial = record("PARTIAL_RECEIPT", "shipments", "shipment_id")
    assert (
        0
        < sum(
            r["received_qty"]
            for r in data["goods_receipts"]
            if r["shipment_id"] == partial["shipment_id"]
        )
        < partial["shipped_qty"]
    )
    overdue = record("OVERDUE_PO", "purchase_order_lines", "po_line_id")
    assert overdue["due_date"] < REFERENCE and overdue["status"] != "RECEIVED"
    assert (
        sum(
            r["sku_id"] == labels["SINGLE_SOURCE"]["entity"]
            for r in data["supplier_products"]
        )
        == 1
    )
    assert (
        record("INACTIVE_SUPPLIER", "suppliers", "supplier_id")["status"] == "INACTIVE"
    )
    assert (
        record("EXPIRED_CONTRACT", "contracts", "contract_id")["valid_until"]
        < REFERENCE
    )
    for label, field in [
        ("INVOICE_QUANTITY_DISCREPANCY", "invoiced_qty"),
        ("INVOICE_PRICE_DISCREPANCY", "unit_price"),
    ]:
        assert (
            Decimal(labels[label]["attempt"][field])
            > record(label, "invoice_lines", "invoice_line_id")[field]
        )


def test_lifecycle():
    with pytest.raises(ValueError):
        transition("shipments", {"status": "DELIVERED"}, "IN_TRANSIT")


@pytest.mark.integration
def test_replay_schema_constraints():
    settings = Settings()
    first = run("seed", settings)
    assert first == run("seed", settings)
    engine = create_engine(settings.database_url)
    with engine.connect() as db:
        assert set(metadata.tables) <= set(inspect(db).get_table_names())
        assert any(
            x["name"] == "ix_ledger_position_time"
            for x in inspect(db).get_indexes("inventory_ledger")
        )
        assert isinstance(
            db.scalar(text("SELECT unit_price FROM invoice_lines LIMIT 1")), Decimal
        )
        for sql in [
            "UPDATE purchase_order_lines SET ordered_qty=0 WHERE po_line_id='PL0001'",
            "UPDATE purchase_orders SET supplier_id='UNKNOWN' WHERE po_id='PO0001'",
            "INSERT INTO invoices SELECT 'REJECT-001',supplier_id,invoice_number,invoice_date,currency,status,created_at FROM invoices WHERE invoice_id='INV0001'",
        ]:
            with pytest.raises(IntegrityError), db.begin_nested():
                db.execute(text(sql))
        db.execute(
            text(
                "INSERT INTO contracts SELECT contract_id,2,supplier_id,valid_from,valid_until,status,delivery_terms,payment_terms,penalty_terms FROM contracts WHERE contract_id='CT014'"
            )
        )
        assert (
            db.scalar(text("SELECT count(*) FROM contracts WHERE contract_id='CT014'"))
            == 2
        )
        db.rollback()
    engine.dispose()


@pytest.mark.integration
def test_business_api():
    run("seed", Settings())
    with TestClient(create_app()) as client:
        for path, total in [
            ("suppliers", 30),
            ("products", 100),
            ("warehouses", 3),
            ("purchase-orders", 400),
            ("shipments", 1124),
            ("invoices", 600),
            ("inventory", 300),
        ]:
            result = client.get(
                "/api/v1/" + path, params={"page_size": 2, "page": 2}
            ).json()
            assert result["total"] == total
            assert 0 < len(result["items"]) <= 2
        for route, key in [
            ("suppliers/S014", "products"),
            ("products/SKU023", "sources"),
            ("purchase-orders/PO0001", "lines"),
        ]:
            assert client.get("/api/v1/" + route).json()[key]
        assert (
            client.get("/api/v1/inventory?sku_id=SKU023&warehouse_id=WH001").json()[
                "items"
            ][0]["available"]
            == 40
        )
        assert client.get("/api/v1/suppliers?q=unknown").json()["total"] == 0
        assert (
            client.get("/api/v1/suppliers?sort=-supplier_id").json()["items"][0][
                "supplier_id"
            ]
            == "S030"
        )
        for route, status in [
            ("suppliers/missing", 404),
            ("suppliers?sort=invalid", 422),
            ("inventory?page=0", 422),
        ]:
            error = client.get("/api/v1/" + route)
            assert (
                error.status_code == status
                and error.json()["error"]["trace_id"] == error.headers["x-trace-id"]
            )
        assert (
            client.get("/api/v1/dataset/summary").json()["counts"][
                "purchase_order_lines"
            ]
            == 1000
        )
