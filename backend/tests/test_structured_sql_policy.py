import pytest
from sqlalchemy import create_engine, text

from app.structured_retrieval.entities import resolve_entity
from app.structured_retrieval.registry import TOOL_REGISTRY, list_tools
from app.structured_retrieval.schemas import RetrievalState, SQLProposal
from app.structured_retrieval.sql_executor import (
    execute_analytical_query,
    validate_proposal,
)
from app.structured_retrieval.sql_policy import SQLRejected, validate_analytical_sql


def test_registry_exposes_typed_tool_metadata_and_required_contract_fields():
    tools = list_tools()
    assert len(tools) == 9
    assert {tool["name"] for tool in tools} == set(TOOL_REGISTRY)
    assert all(tool["input_schema"].get("properties") for tool in tools)
    assert all(tool["supported_entity_types"] for tool in tools)
    assert all(tool["evidence_provenance"] for tool in tools)


def test_sql_validator_accepts_approved_parameterized_select_and_adds_server_row_cap():
    query = validate_analytical_sql(
        "SELECT sku_id, available_quantity FROM analytics.v_inventory_position "
        "WHERE sku_id=:sku ORDER BY sku_id",
        {"sku": "SKU023"},
    )
    assert query.views == ("v_inventory_position",)
    assert query.parameters == {"sku": "SKU023"}
    assert query.limit is None
    assert query.execution_sql.endswith("LIMIT 201")
    assert "%(sku)s" in query.execution_sql


def test_sql_validator_supports_count_star_and_approved_view_joins():
    count = validate_analytical_sql("SELECT COUNT(*) AS n FROM analytics.v_inventory_position")
    joined = validate_analytical_sql(
        "SELECT i.sku_id, p.purchase_order_line_id "
        "FROM analytics.v_inventory_position i "
        "JOIN analytics.v_purchase_order_lines p ON p.sku_id=i.sku_id LIMIT 10"
    )
    assert count.execution_sql.endswith("LIMIT 201")
    assert joined.views == ("v_inventory_position", "v_purchase_order_lines")
    assert joined.limit == 10


@pytest.mark.parametrize("query,code", [
    ("INSERT INTO analytics.v_inventory_position (sku_id) VALUES ('X')", "SELECT_ONLY"),
    ("UPDATE analytics.v_inventory_position SET sku_id='x'", "SELECT_ONLY"),
    ("DELETE FROM analytics.v_inventory_position", "SELECT_ONLY"),
    ("MERGE INTO analytics.v_inventory_position USING analytics.v_inventory_position t ON true WHEN MATCHED THEN DELETE", "SELECT_ONLY"),
    ("DROP TABLE analytics.v_inventory_position", "SELECT_ONLY"),
    ("ALTER TABLE analytics.v_inventory_position ADD COLUMN secret text", "SELECT_ONLY"),
    ("CREATE TABLE analytics.pwned(id int)", "SELECT_ONLY"),
    ("TRUNCATE TABLE analytics.v_inventory_position", "SELECT_ONLY"),
    ("COPY analytics.v_inventory_position TO '/tmp/leak'", "SELECT_ONLY"),
    ("CALL analytics.admin_task()", "SELECT_ONLY"),
    ("DO $$ BEGIN PERFORM 1; END $$", "SELECT_ONLY"),
    ("SELECT sku_id FROM analytics.v_inventory_position; DELETE FROM public.suppliers", "MULTIPLE_STATEMENTS"),
    ("WITH x AS (DELETE FROM public.suppliers RETURNING supplier_id) SELECT supplier_id FROM x", "NESTED_QUERY_UNSUPPORTED"),
    ("SELECT sku_id FROM public.suppliers", "UNAPPROVED_RELATION"),
    ("SELECT rolname FROM pg_catalog.pg_roles", "UNAPPROVED_RELATION"),
    ("SELECT table_name FROM information_schema.tables", "UNAPPROVED_RELATION"),
    ("SELECT * FROM analytics.v_inventory_position", "STAR_PROJECTION_FORBIDDEN"),
    ("SELECT sku_id INTO new_table FROM analytics.v_inventory_position", "UNSAFE_QUERY_CONSTRUCT"),
    ("SELECT sku_id FROM analytics.v_inventory_position FOR UPDATE", "UNSAFE_QUERY_CONSTRUCT"),
    ("SELECT pg_sleep(1) FROM analytics.v_inventory_position", "UNAPPROVED_FUNCTION"),
    ("SELECT pg_read_file('/etc/passwd') AS content FROM analytics.v_inventory_position", "UNAPPROVED_FUNCTION"),
    ("SELECT set_config('search_path','public',false) FROM analytics.v_inventory_position", "UNAPPROVED_FUNCTION"),
    ("SELECT dblink_connect('host=127.0.0.1') FROM analytics.v_inventory_position", "UNAPPROVED_FUNCTION"),
    ("SELECT pg_ls_dir('/') FROM analytics.v_inventory_position", "UNAPPROVED_FUNCTION"),
    ("SELECT sku_id FROM analytics.v_inventory_position LIMIT 201", "LIMIT_OUT_OF_RANGE"),
    ("SELECT missing_column FROM analytics.v_inventory_position", "AMBIGUOUS_OR_UNAPPROVED_COLUMN"),
    ("SELECT sku_id FROM analytics.v_inventory_position i JOIN analytics.v_purchase_order_lines p ON i.sku_id=p.sku_id", "AMBIGUOUS_OR_UNAPPROVED_COLUMN"),
    ("SELECT sku_id FROM analytics.v_inventory_position WHERE sku_id=:sku", "SQL_PARAMETER_MISMATCH"),
    ("SELECT sku_id FROM analytics.v_inventory_position WHERE sku_id=$1", "UNSUPPORTED_AST_NODE"),
    ("SELECT sku_id FROM analytics.v_inventory_position WHERE sku_id=:sku OR sku_id=:sku2", "SQL_PARAMETER_MISMATCH"),
    ("SELECT sku_id FROM analytics.v_inventory_position UNION SELECT supplier_id FROM analytics.v_supplier_performance", "NESTED_QUERY_UNSUPPORTED"),
    ("WITH RECURSIVE x(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM x WHERE n<2) SELECT n FROM x", "NESTED_QUERY_UNSUPPORTED"),
    ("SELECT sku_id FROM analytics.v_inventory_position WHERE public.sku_id='SKU023'", "UNAPPROVED_SCHEMA_REFERENCE"),
    ("SELECT sku_id FROM analytics.v_inventory_position OFFSET 1.5", "OFFSET_MUST_BE_INTEGER"),
    ("SELECT sku_id FROM analytics.v_inventory_position OFFSET 1e2", "OFFSET_MUST_BE_INTEGER"),
    ("SELECT sku_id FROM analytics.v_inventory_position OFFSET -1", "OFFSET_MUST_BE_LITERAL"),
])
def test_sql_validator_rejects_unsafe_or_unsupported_queries(query, code):
    with pytest.raises(SQLRejected) as error:
        validate_analytical_sql(query)
    assert error.value.classification == code


def test_proposal_must_declare_the_same_approved_views():
    proposal = SQLProposal(
        user_question="List current inventory",
        proposed_sql="SELECT sku_id FROM analytics.v_inventory_position",
        intended_views=["v_supplier_performance"],
    )
    with pytest.raises(SQLRejected, match="DECLARED_VIEW_MISMATCH"):
        validate_proposal(proposal)


def test_query_identity_changes_with_bound_values():
    sql = "SELECT sku_id FROM analytics.v_inventory_position WHERE sku_id=:sku"
    first = validate_analytical_sql(sql, {"sku": "SKU023"})
    second = validate_analytical_sql(sql, {"sku": "SKU064"})
    assert first.query_id != second.query_id


def test_unconfigured_analytical_role_fails_closed_without_database_fallback():
    proposal = SQLProposal(
        user_question="Count inventory rows",
        proposed_sql="SELECT COUNT(*) AS row_count FROM analytics.v_inventory_position",
        intended_views=["v_inventory_position"],
    )
    result = execute_analytical_query(None, proposal, trace_id="trace")
    assert result["state"] == RetrievalState.EXECUTION_FAILED
    assert result["error_classification"] == "ANALYTICS_ROLE_NOT_CONFIGURED"


def test_unenforced_business_date_is_rejected():
    proposal = SQLProposal(
        user_question="Inventory as of date",
        proposed_sql="SELECT sku_id FROM analytics.v_inventory_position LIMIT 1",
        intended_views=["v_inventory_position"],
        business_date="2026-10-01",
    )
    with pytest.raises(SQLRejected, match="BUSINESS_DATE_NOT_ENFORCED"):
        validate_proposal(proposal)


def test_entity_resolution_prioritizes_identifier_then_reports_ambiguous_names():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as db:
        db.execute(text("CREATE TABLE suppliers (supplier_id TEXT PRIMARY KEY,name TEXT NOT NULL,status TEXT NOT NULL)"))
        db.execute(text("INSERT INTO suppliers VALUES ('S014','Arbor','ACTIVE'),('S021','Arbor','ACTIVE'),('S999','S014','ACTIVE')"))
        by_id = resolve_entity(db, "SUPPLIER", " s014 ")
        by_name = resolve_entity(db, "SUPPLIER", "Arbor")
        missing = resolve_entity(db, "SUPPLIER", "does not exist")
    engine.dispose()
    assert by_id["state"] == RetrievalState.SUCCESS
    assert by_id["match_kind"] == "EXACT_IDENTIFIER"
    assert by_id["candidates"][0]["supplier_id"] == "S014"
    assert by_name["state"] == RetrievalState.CLARIFICATION_REQUIRED
    assert {row["supplier_id"] for row in by_name["candidates"]} == {"S014", "S021"}
    assert missing["state"] == RetrievalState.EMPTY_RESULT
