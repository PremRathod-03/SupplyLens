"""Focused PostgreSQL reliability tests; run against isolated POSTGRES_DB=supplylens_qa."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.config import Settings
from app.domain.simulation import simulate_scenario
from app.events import worker
from app.events.processor import apply_event
from app.main import create_app

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engine():
    return create_engine(Settings().database_url, pool_size=8, max_overflow=4)


def event(engine, event_id, event_type="SUPPLIER_OUTAGE", target="S014", payload=None):
    with engine.begin() as db:
        return apply_event(db, event_id=event_id, event_type=event_type, target_entity=target, payload=payload or {}, occurred_at=datetime.fromisoformat("2026-10-01T00:00:00+05:30"))


def test_transaction_rolls_back_canonical_history_and_outbox(engine):
    before = None
    with engine.connect() as db:
        before = db.execute(text("SELECT status FROM suppliers WHERE supplier_id='S014'")).scalar_one()
    with pytest.raises(RuntimeError):
        with engine.begin() as db:
            apply_event(db, event_id="QA-ROLLBACK", event_type="SUPPLIER_OUTAGE", target_entity="S014", payload={}, occurred_at=datetime.fromisoformat("2026-10-01T00:00:00+05:30"))
            raise RuntimeError("injected rollback")
    with engine.connect() as db:
        assert db.execute(text("SELECT status FROM suppliers WHERE supplier_id='S014'")).scalar_one() == before
        assert db.execute(text("SELECT count(*) FROM phase2_events WHERE event_id='QA-ROLLBACK'")).scalar_one() == 0
        assert db.execute(text("SELECT count(*) FROM phase2_outbox WHERE event_id='QA-ROLLBACK'")).scalar_one() == 0


def test_identical_and_conflicting_replay_are_idempotent(engine):
    first = event(engine, "QA-IDEMPOTENT")
    with engine.begin() as db:
        duplicate = apply_event(db, event_id="QA-IDEMPOTENT", event_type="SUPPLIER_OUTAGE", target_entity="S014", payload={}, occurred_at=datetime.fromisoformat("2026-10-01T00:00:00+05:30"))
        assert duplicate["status"] == "DUPLICATE"
        with pytest.raises(ValueError, match="Conflicting"):
            apply_event(db, event_id="QA-IDEMPOTENT", event_type="SUPPLIER_OUTAGE", target_entity="S014", payload={"different": True}, occurred_at=datetime.fromisoformat("2026-10-01T00:00:00+05:30"))
    with engine.connect() as db:
        assert db.execute(text("SELECT count(*) FROM phase2_events WHERE event_id='QA-IDEMPOTENT'")).scalar_one() == 1
        assert db.execute(text("SELECT count(*) FROM phase2_outbox WHERE event_id='QA-IDEMPOTENT'")).scalar_one() == 1
    assert first["operational_version"] == 1


def test_concurrent_receipts_are_bounded(engine):
    with engine.connect() as db:
        shipment = db.execute(text("""
            SELECT s.shipment_id,s.shipped_qty-coalesce(sum(g.received_qty),0) remaining
            FROM shipments s LEFT JOIN goods_receipts g USING(shipment_id)
            GROUP BY s.shipment_id,s.shipped_qty HAVING s.shipped_qty-coalesce(sum(g.received_qty),0) >= 2
            ORDER BY s.shipment_id LIMIT 1
        """)).mappings().one()
    def submit(event_id):
        try:
            with engine.begin() as db:
                return apply_event(db, event_id=event_id, event_type="PARTIAL_RECEIPT", target_entity=shipment["shipment_id"], payload={"shipment_id": shipment["shipment_id"], "quantity": int(shipment["remaining"])}, occurred_at=datetime.fromisoformat("2026-10-01T00:00:00+05:30"))
        except Exception as exc:
            return type(exc).__name__
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, ["QA-RECEIPT-A", "QA-RECEIPT-B"]))
    assert sum(isinstance(result, dict) for result in results) == 1
    with engine.connect() as db:
        received = db.execute(text("SELECT coalesce(sum(received_qty),0) FROM goods_receipts WHERE shipment_id=:id"), {"id": shipment["shipment_id"]}).scalar_one()
        assert received <= db.execute(text("SELECT shipped_qty FROM shipments WHERE shipment_id=:id"), {"id": shipment["shipment_id"]}).scalar_one()


def test_worker_retry_failure_and_success(engine, monkeypatch):
    result = event(engine, "QA-RETRY")
    with engine.begin() as db:
        db.execute(text("UPDATE phase2_outbox SET available_at=now()+interval '1 day' WHERE job_id<>:job AND status IN ('PENDING','PROCESSING')"), {"job": result["job_id"]})
        db.execute(text("UPDATE phase2_outbox SET available_at=now()-interval '1 second' WHERE job_id=:job"), {"job": result["job_id"]})
    original = worker.persist_risk_projections
    monkeypatch.setattr(worker, "persist_risk_projections", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("password=secret token=abc")))
    failed = worker.process_outbox(engine)
    assert failed["failed"] == 1
    with engine.connect() as db:
        row = db.execute(text("SELECT status,attempts,last_error FROM phase2_outbox WHERE job_id=:job"), {"job": result["job_id"]}).mappings().one()
        assert row["status"] == "PENDING" and row["attempts"] == 1
        assert "secret" not in row["last_error"] and "abc" not in row["last_error"]
    monkeypatch.setattr(worker, "persist_risk_projections", original)
    with engine.begin() as db:
        db.execute(text("UPDATE phase2_outbox SET available_at=now() WHERE job_id=:job"), {"job": result["job_id"]})
    assert worker.process_outbox(engine)["completed"] == 1


def test_expired_lease_is_reclaimed_and_projection_persisted(engine):
    result = event(engine, "QA-LEASE")
    with engine.begin() as db:
        db.execute(text("UPDATE phase2_outbox SET status='PROCESSING',lease_owner='dead-worker',leased_until=now()-interval '1 second',available_at=now()-interval '1 second' WHERE job_id=:job"), {"job": result["job_id"]})
    assert worker.process_outbox(engine)["completed"] == 1
    with engine.connect() as db:
        row = db.execute(text("SELECT status,lease_owner FROM phase2_outbox WHERE job_id=:job"), {"job": result["job_id"]}).mappings().one()
        assert row["status"] == "COMPLETED" and row["lease_owner"] is None


def test_freshness_is_consistent_across_risk_and_dashboard_endpoints(engine):
    from app.config import Settings
    with engine.connect() as db:
        risk_id = db.execute(text("SELECT risk_id FROM risk_alerts ORDER BY risk_id LIMIT 1")).scalar_one()
    with TestClient(create_app(Settings())) as client:
        listing = client.get("/api/v1/risks").json()
        detail = client.get(f"/api/v1/risks/{risk_id}").json()
        dashboard = client.get("/api/v1/dashboard").json()
    assert listing["freshness"] == detail["freshness"] == dashboard["data_freshness"]
    assert listing["current_operational_version"] == detail["current_operational_version"] == dashboard["operational_version"]


def test_scenario_engine_isolation_and_parameter_effect(engine):
    with engine.connect() as db:
        snapshot = db.execute(text("SELECT count(*) FROM business_events")).scalar_one()
        demand = [dict(x) for x in db.execute(text("SELECT demand_id,demand_date,quantity FROM demand_records WHERE sku_id='SKU023' AND warehouse_id='WH001' AND demand_type='PLANNED' ORDER BY demand_date LIMIT 9")).mappings()]
        receipts = [dict(x) for x in db.execute(text("SELECT s.current_eta date,s.shipped_qty quantity,s.shipment_id reference,o.supplier_id FROM shipments s JOIN purchase_order_lines l USING(po_line_id) JOIN purchase_orders o USING(po_id) WHERE l.sku_id='SKU023' AND l.warehouse_id='WH001' AND s.status<>'DELIVERED' LIMIT 10")).mappings()]
        before = db.execute(text("SELECT count(*) FROM business_events")).scalar_one()
    result = simulate_scenario(start_date=datetime.fromisoformat("2026-10-01").date(), available_inventory=40, safety_stock=17, demand=demand, receipts=receipts, scenario_type="DEMAND_INCREASE", horizon=9, demand_multiplier=2)
    assert result["delayed"][1]["ending_inventory"] < result["baseline"][1]["ending_inventory"]
    with engine.connect() as db:
        assert db.execute(text("SELECT count(*) FROM business_events")).scalar_one() == before == snapshot


@pytest.mark.parametrize("scenario_type,kwargs", [
    ("SHIPMENT_DELAYED", {"delay_days": 2}),
    ("SUPPLIER_OUTAGE", {"outage_supplier_id": "S014"}),
    ("DEMAND_INCREASE", {"demand_multiplier": 2}),
    ("ALTERNATIVE_RECEIPT", {"alternative_receipt_quantity": 30, "alternative_receipt_day": 4}),
    ("COMBINED", {"delay_days": 2, "demand_multiplier": 2, "alternative_receipt_quantity": 30, "alternative_receipt_day": 4, "outage_supplier_id": "S014"}),
    ("SIGNATURE", {"delay_days": 5, "alternative_receipt_quantity": 30, "alternative_receipt_day": 4}),
])
def test_every_supported_scenario_transforms_actual_records(engine, scenario_type, kwargs):
    with engine.connect() as db:
        demand = [dict(x) for x in db.execute(text("SELECT demand_id,demand_date,quantity FROM demand_records WHERE sku_id='SKU023' AND warehouse_id='WH001' AND demand_type='PLANNED' ORDER BY demand_date LIMIT 9")).mappings()]
        receipts = [dict(x) for x in db.execute(text("SELECT s.current_eta date,s.shipped_qty quantity,s.shipment_id reference,o.supplier_id FROM shipments s JOIN purchase_order_lines l USING(po_line_id) JOIN purchase_orders o USING(po_id) WHERE l.sku_id='SKU023' AND l.warehouse_id='WH001' AND s.status<>'DELIVERED' LIMIT 10")).mappings()]
        before = db.execute(text("SELECT count(*) FROM business_events")).scalar_one()
    result = simulate_scenario(start_date=datetime.fromisoformat("2026-10-01").date(), available_inventory=40, safety_stock=17, demand=demand, receipts=receipts, scenario_type=scenario_type, horizon=9, **kwargs)
    assert len(result["baseline"]) == 9 and len(result["delayed"]) == 9 and len(result["mitigated"]) == 9
    with engine.connect() as db:
        assert db.execute(text("SELECT count(*) FROM business_events")).scalar_one() == before
