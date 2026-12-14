import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import Settings
from app.main import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def client():
    with TestClient(create_app(Settings())) as test_client:
        yield test_client


def test_tools_registry_and_trace_contract(client):
    response = client.get("/api/v1/retrieval/sql/tools")
    assert response.status_code == 200
    body = response.json()
    assert body["access_scope"] == "LOCAL_DEMO"
    assert {tool["name"] for tool in body["tools"]} == {
        "get_inventory", "get_projected_inventory", "get_supplier_performance",
        "get_open_purchase_orders", "get_delayed_shipments", "get_procurement_spend",
        "get_invoice_discrepancies", "get_alternative_suppliers", "get_risk_details",
    }
    assert response.headers["X-Trace-ID"]
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/v1/retrieval/sql/execute-query" not in paths
    assert "/api/v1/retrieval/sql/execute" in paths


def test_entity_resolution_exact_ambiguous_missing_and_parameter_injection(client):
    exact = client.post("/api/v1/retrieval/sql/resolve-entities", json={"entity_type": "SUPPLIER", "reference": " s014 "})
    ambiguous = client.post("/api/v1/retrieval/sql/resolve-entities", json={"entity_type": "SUPPLIER", "reference": "Arbor"})
    missing = client.post("/api/v1/retrieval/sql/resolve-entities", json={"entity_type": "PRODUCT", "reference": "SKU99999"})
    injected = client.post("/api/v1/retrieval/sql/resolve-entities", json={"entity_type": "SUPPLIER", "reference": "S014' OR 1=1 --"})
    assert exact.json()["state"] == "SUCCESS"
    assert exact.json()["candidates"][0]["supplier_id"] == "S014"
    assert ambiguous.json()["state"] == "CLARIFICATION_REQUIRED"
    assert len(ambiguous.json()["candidates"]) > 1
    assert missing.json()["state"] == "EMPTY_RESULT"
    assert injected.json()["state"] == "EMPTY_RESULT"


def test_inventory_projection_and_source_provenance(client):
    response = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_inventory", "parameters": {"sku_id": "SKU064", "warehouse_id": "WH001"},
    })
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "SUCCESS"
    item = body["items"][0]
    assert item["sku_id"] == "SKU064" and item["warehouse_id"] == "WH001"
    assert item["ledger_on_hand"] - item["reserved"] == item["available"]
    assert body["evidence"][0]["source_type"] == "SQL"
    assert body["evidence"][0]["source_record_ids"]
    assert body["evidence"][0]["units"]["available"] == "units"

    projection = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_projected_inventory", "parameters": {"sku_id": "SKU023", "warehouse_id": "WH001", "horizon": 9},
    }).json()
    assert projection["state"] == "SUCCESS"
    assert len(projection["items"][0]["days"]) == 9
    assert "missing_demand_dates" in projection["items"][0]


def test_shipment_po_invoice_spend_and_alternative_supplier_relationships(client):
    with client.app.state.db.sql.connect() as db:
        source_shipment = db.execute(text("""
            SELECT status,original_eta,current_eta FROM shipments WHERE shipment_id='SH0001'
        """)).mappings().one()
    shipment = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_delayed_shipments", "parameters": {"shipment_id": "SH0001"},
    }).json()
    assert shipment["state"] == "SUCCESS"
    assert shipment["items"][0]["shipment_id"] == "SH0001"
    assert shipment["items"][0]["status"] == source_shipment["status"]
    assert shipment["items"][0]["original_eta"] == str(source_shipment["original_eta"])
    assert shipment["items"][0]["current_eta"] == str(source_shipment["current_eta"])
    if source_shipment["status"] == "DELIVERED":
        expected_delivery_state = "DELIVERED"
    elif source_shipment["current_eta"] > source_shipment["original_eta"]:
        expected_delivery_state = "DELAYED"
    elif source_shipment["current_eta"] < client.app.state.clock.effective_date:
        expected_delivery_state = "OVERDUE"
    else:
        expected_delivery_state = "ON_TIME"
    assert shipment["items"][0]["delivery_state"] == expected_delivery_state

    orders = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_open_purchase_orders", "parameters": {"supplier_id": "S014", "sku_id": "SKU023", "status": "CLOSED", "limit": 200},
    }).json()
    line = next(row for row in orders["items"] if row["po_id"] == "PO0073" and row["po_line_id"] == "PL0218")
    assert line["sku_id"] == "SKU023" and line["ordered_qty"] == 60
    assert line["unit_price"] == "2321.62"

    invoice = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_invoice_discrepancies", "parameters": {"invoice_id": "INV0449"},
    }).json()
    assert invoice["state"] == "SUCCESS"
    invoice_line = invoice["items"][0]["lines"][0]
    assert (invoice_line["po_id"], invoice_line["po_line_id"], invoice_line["sku_id"]) == ("PO0073", "PL0218", "SKU023")
    assert invoice_line["received_qty"] == 60 and invoice_line["invoiced_qty"] == 15
    assert invoice["items"][0]["classification"] == "MATCHED"

    spend = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_procurement_spend", "parameters": {"supplier_id": "S014", "sku_id": "SKU023"},
    }).json()
    assert spend["items"][0]["currency"] == "INR"
    assert spend["items"][0]["financial_semantics"].startswith("Canonical quantity")

    alternatives = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_alternative_suppliers", "parameters": {"sku_id": "SKU023", "required_quantity": 60, "supplier_id": "S021"},
    }).json()
    assert alternatives["state"] == "SUCCESS"
    assert alternatives["items"][0]["supplier_id"] == "S021"
    assert alternatives["items"][0]["contract_validity"]


def test_missing_or_invalid_inputs_return_explicit_states(client):
    missing = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_inventory", "parameters": {"sku_id": "SKU999", "warehouse_id": "WH999"},
    })
    unknown_tool = client.post("/api/v1/retrieval/sql/execute", json={"tool_name": "raw_sql", "parameters": {"sql": "SELECT 1"}})
    invalid = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_projected_inventory", "parameters": {"sku_id": "SKU023", "warehouse_id": "WH001", "horizon": 91},
    })
    assert missing.status_code == 200, missing.text
    assert unknown_tool.status_code == 200, unknown_tool.text
    assert missing.json()["state"] == "EMPTY_RESULT"
    assert unknown_tool.json()["state"] == "REJECTED_QUERY"
    assert invalid.status_code == 422


def test_client_cannot_expand_local_demo_access_scope(client):
    response = client.post("/api/v1/retrieval/sql/execute", json={
        "tool_name": "get_inventory",
        "parameters": {"sku_id": "SKU023", "warehouse_id": "WH001", "access_scope": "ALL_TENANTS"},
    })
    assert response.status_code == 422
