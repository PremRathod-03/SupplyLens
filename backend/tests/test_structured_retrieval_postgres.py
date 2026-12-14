from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import Settings
from app.db.connections import Connections
from app.structured_retrieval.role_verification import verify_analytical_role
from app.structured_retrieval.schemas import SQLProposal
from app.structured_retrieval.sql_executor import execute_analytical_query
from app.structured_retrieval.sql_policy import VIEW_COLUMNS
from app.structured_retrieval.tools import execute_tool

pytestmark = pytest.mark.integration


@pytest.fixture
def connections():
    value = Connections(Settings())
    yield value
    value.close()


def test_all_approved_analytical_views_are_selectable_by_dedicated_role(connections):
    assert connections.analytics_sql is not None
    with connections.analytics_sql.connect() as connection:
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql("SET LOCAL statement_timeout='3000ms'")
            for view_name in sorted(VIEW_COLUMNS):
                row_count = connection.exec_driver_sql(
                    f"SELECT COUNT(*) FROM analytics.{view_name}"
                ).scalar_one()
                assert row_count >= 0, view_name


def test_postgres_role_denies_canonical_writes_temp_objects_role_escalation_and_sleep(connections):
    engine = connections.analytics_sql
    assert engine is not None
    denied = {
        "canonical read": "SELECT supplier_id FROM public.suppliers LIMIT 1",
        "insert": "INSERT INTO public.suppliers(supplier_id) VALUES ('P5A-TEST')",
        "temporary table": "CREATE TEMP TABLE p5a_temp_denied(id integer)",
        "role escalation": "SET ROLE supplylens",
        "unsafe sleep function": "SELECT pg_catalog.pg_sleep(0.01)",
    }
    for label, statement in denied.items():
        with pytest.raises(DBAPIError):
            with engine.connect() as connection:
                with connection.begin():
                    connection.exec_driver_sql(statement)


def test_database_enforces_read_only_transaction_and_statement_timeout(connections):
    engine = connections.analytics_sql
    assert engine is not None
    with pytest.raises(DBAPIError) as timeout_error:
        with engine.connect() as connection:
            with connection.begin():
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                connection.exec_driver_sql("SET LOCAL statement_timeout='50ms'")
                connection.exec_driver_sql(
                    "SELECT sum(value) FROM generate_series(1,1000000000) AS g(value)"
                ).scalar_one()
    assert getattr(timeout_error.value.orig, "sqlstate", None) == "57014"


def test_executor_adds_server_side_row_limit_and_binds_injection_text(connections, monkeypatch):
    engine = connections.analytics_sql
    assert engine is not None
    # Exercise executor mechanics against the dedicated database role while
    # separately reporting the live role-audit failure in its own test.
    monkeypatch.setattr("app.structured_retrieval.sql_executor.verify_analytical_role", lambda _: {"passed": True})
    unbounded = SQLProposal(
        user_question="List products in inventory positions",
        proposed_sql="SELECT sku_id FROM analytics.v_inventory_position",
        intended_views=["v_inventory_position"],
    )
    result = execute_analytical_query(engine, unbounded, trace_id="limit-test")
    assert result["state"] == "SUCCESS"
    assert len(result["rows"]) == 200
    assert result["truncated"] is True

    injected = SQLProposal(
        user_question="Resolve a product identifier",
        proposed_sql="SELECT sku_id FROM analytics.v_inventory_position WHERE sku_id=:sku",
        parameters={"sku": "SKU023' OR true --"},
        intended_views=["v_inventory_position"],
    )
    result = execute_analytical_query(engine, injected, trace_id="bind-test")
    assert result["state"] == "EMPTY_RESULT"
    assert result["rows"] == []


def test_executor_fails_closed_when_live_role_audit_fails(connections):
    engine = connections.analytics_sql
    assert engine is not None
    proposal = SQLProposal(
        user_question="Read an approved inventory view",
        proposed_sql="SELECT sku_id FROM analytics.v_inventory_position LIMIT 1",
        intended_views=["v_inventory_position"],
    )
    audit = verify_analytical_role(engine)
    result = execute_analytical_query(engine, proposal, trace_id="role-audit-test")
    if audit["passed"]:
        assert result["state"] == "SUCCESS"
    else:
        assert result["state"] == "EXECUTION_FAILED"
        assert result["error_classification"] == "ANALYTICS_ROLE_POLICY_FAILED"


def test_historical_supplier_metrics_ignore_receipts_posted_after_period_end(connections):
    with connections.sql.connect() as db:
        transaction = db.begin()
        try:
            parameters = {"supplier_id": "S021", "start_date": date(2026, 7, 3), "end_date": date(2026, 10, 1)}
            before = execute_tool(db, "get_supplier_performance", parameters, effective_date=date(2026, 10, 1))["items"][0]
            db.execute(text("""
                INSERT INTO goods_receipts(receipt_id,shipment_id,po_line_id,received_qty,received_at,status)
                VALUES ('P5A-FUTURE-RECEIPT','SH0926','PL0824',50,'2026-10-02 12:00:00+05:30','POSTED')
            """))
            after = execute_tool(db, "get_supplier_performance", parameters, effective_date=date(2026, 10, 1))["items"][0]
            assert after["otif_denominator"] == before["otif_denominator"]
            assert after["otif_percent"] == before["otif_percent"]
            assert after["eligible_completed_order_count"] == before["eligible_completed_order_count"]
        finally:
            transaction.rollback()


def test_invoice_reconciliation_includes_cumulative_prior_invoices(connections):
    with connections.sql.connect() as db:
        transaction = db.begin()
        try:
            prior_quantity = db.execute(text("""
                SELECT coalesce(sum(il.invoiced_qty),0)
                FROM invoice_lines il JOIN invoices i USING(invoice_id)
                WHERE il.po_line_id='PL0218' AND i.invoice_date<=DATE '2026-09-02'
            """)).scalar_one()
            db.execute(text("""
                INSERT INTO invoices(invoice_id,supplier_id,invoice_number,invoice_date,currency,status,created_at)
                VALUES ('INV-P5A-CUMULATIVE','S014','P5A-CUMULATIVE',DATE '2026-09-02','INR','APPROVED','2026-09-02 12:00:00+05:30')
            """))
            db.execute(text("""
                INSERT INTO invoice_lines(invoice_line_id,invoice_id,po_line_id,invoiced_qty,unit_price,tax_amount)
                VALUES ('IL-P5A-CUMULATIVE','INV-P5A-CUMULATIVE','PL0218',50,2321.62,0)
            """))
            result = execute_tool(db, "get_invoice_discrepancies", {"invoice_id": "INV-P5A-CUMULATIVE"}, effective_date=date(2026, 10, 1))
            item = result["items"][0]
            line = item["lines"][0]
            assert item["classification"] == "QUANTITY_MISMATCH"
            assert line["cumulative_invoiced_qty"] == prior_quantity + 50
            assert line["cumulative_quantity_discrepancy"] == prior_quantity + 50 - line["received_qty"]
            assert "INV0449" in line["cumulative_supporting_invoice_ids"]
            assert "INV0449" in result["evidence"][0].source_record_ids
        finally:
            transaction.rollback()


def test_alternative_supplier_is_not_feasible_after_relationship_expiry(connections):
    with connections.sql.connect() as db:
        result = execute_tool(db, "get_alternative_suppliers", {
            "sku_id": "SKU023", "required_quantity": 60, "required_date": date(2028, 1, 1), "supplier_id": "S021",
        }, effective_date=date(2026, 10, 1))
    assert result["items"][0]["product_eligibility"] is False
    assert result["items"][0]["feasible"] is False
    assert "PRODUCT_RELATIONSHIP_NOT_VALID_FOR_REQUIRED_DATE" in result["items"][0]["reasons"]


def test_role_audit_reports_but_does_not_hide_default_public_catalog_grants(connections):
    engine = connections.analytics_sql
    assert engine is not None
    report = verify_analytical_role(engine)
    assert report["role_attributes_safe"] is True
    assert report["search_path_safe"] is True
    assert report["transaction_read_only"] is True
    assert report["canonical_relation_privileges"] == []
    assert report["canonical_sequence_privileges"] == []
    assert report["public_function_execute_privileges"] == []
    assert report["approved_views_select_only"] is True
    assert report["no_unapproved_application_privileges"] is True
    assert report["system_catalog_select_via_public"] is True
    assert report["information_schema_select_via_public"] is True
    assert report["system_metadata_visibility_disclosed"] is True
    assert report["passed"] is True


def test_analyst_system_metadata_visibility_is_disclosed(connections):
    engine = connections.analytics_sql
    assert engine is not None
    report = verify_analytical_role(engine)
    assert report["passed"] is True
    assert report["system_metadata_visibility_disclosed"] is True
    for relation in ("pg_catalog.pg_roles", "pg_catalog.pg_class", "information_schema.tables"):
        with engine.connect() as connection:
            connection.exec_driver_sql(f"SELECT 1 FROM {relation} LIMIT 0")
