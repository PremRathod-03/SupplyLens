"""Real PostgreSQL and Neo4j coverage; run only against an isolated seeded database."""

from datetime import date, datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase
from sqlalchemy import create_engine, text

from app.config import Settings
from app.events.processor import apply_event
from app.events.worker import process_outbox
from app.graph_retrieval.canonical import load_snapshot
from app.graph_retrieval.projector import GraphProjector
from app.graph_retrieval.provider import GraphProvider
from app.graph_retrieval.sync import graph_status
from app.graph_retrieval.tools import execute_graph_tool
from app.main import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def projection():
    settings = Settings(neo4j_projection_id=f"phase5b-test-{uuid4().hex}")
    engine = create_engine(settings.database_url, pool_size=4, max_overflow=2)
    driver = GraphDatabase.driver(
        f"bolt://{settings.neo4j_host}:{settings.neo4j_port}",
        auth=("neo4j", settings.neo4j_password.get_secret_value()),
        connection_timeout=settings.request_timeout,
    )
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as db:
        snapshot = load_snapshot(db)
    projector = GraphProjector(
        driver, projection_id=settings.neo4j_projection_id,
        database=settings.neo4j_database, batch_size=settings.neo4j_batch_size,
        timeout_seconds=settings.neo4j_sync_timeout,
    )
    projected = projector.project(snapshot)
    yield settings, engine, driver, snapshot, projector, projected
    with driver.session(database=settings.neo4j_database) as session:
        session.run("MATCH ()-[r]->() WHERE r.graph_projection=$projection DELETE r",
                    projection=settings.neo4j_projection_id).consume()
        session.run("""
            MATCH (n) WHERE n.graph_projection=$projection
              AND NOT EXISTS { MATCH (n)--() }
            DELETE n
        """, projection=settings.neo4j_projection_id).consume()
    driver.close()
    engine.dispose()


def test_projection_counts_identity_direction_and_idempotent_sync(projection):
    settings, engine, driver, snapshot, projector, first = projection
    expected_nodes = {
        "Supplier": "suppliers", "Product": "products", "Warehouse": "warehouses",
        "Contract": "contracts", "PurchaseOrder": "purchase_orders",
    }
    expected_relationships = {
        "SUPPLIES": "supplier_products", "COMPONENT_OF": "bill_of_materials",
        "STOCKED_AT": "inventory_policies", "HAS_CONTRACT": "contracts",
        "ISSUED_TO": "purchase_orders", "CONTAINS": "purchase_order_lines",
    }
    with engine.connect() as db:
        node_counts = {label: db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
                       for label, table in expected_nodes.items()}
        relationship_counts = {kind: db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
                               for kind, table in expected_relationships.items()}
        bom = db.execute(text("SELECT parent_sku,component_sku FROM bill_of_materials ORDER BY parent_sku,component_sku LIMIT 1")).one()
    assert first["node_counts"] == node_counts
    assert first["relationship_counts"] == relationship_counts
    assert first["node_count"] == sum(node_counts.values())
    assert first["relationship_count"] == sum(relationship_counts.values())
    second = projector.project(snapshot)
    assert (second["node_count"], second["relationship_count"]) == (
        first["node_count"], first["relationship_count"]
    )
    with driver.session(database=settings.neo4j_database) as session:
        directed = session.run("""
            MATCH (c:Product {sku_id:$component})-[:COMPONENT_OF]->(p:Product {sku_id:$parent})
            WHERE c.graph_projection=$projection AND p.graph_projection=$projection
            RETURN count(*)
        """, component=bom.component_sku, parent=bom.parent_sku,
             projection=settings.neo4j_projection_id).single()[0]
        reverse = session.run("""
            MATCH (p:Product {sku_id:$parent})-[:COMPONENT_OF]->(c:Product {sku_id:$component})
            WHERE p.graph_projection=$projection AND c.graph_projection=$projection
            RETURN count(*)
        """, component=bom.component_sku, parent=bom.parent_sku,
             projection=settings.neo4j_projection_id).single()[0]
    assert directed == 1
    assert reverse == 0
    assert graph_status(engine, driver, settings=settings)["state"] == "CURRENT"


def test_typed_graph_tools_and_sql_verified_alternative(projection):
    settings, engine, driver, snapshot, _, _ = projection
    provider = GraphProvider(driver, projection_id=settings.neo4j_projection_id,
                             database=settings.neo4j_database, timeout_seconds=4)
    status = graph_status(engine, driver, settings=settings)
    with engine.connect() as db:
        direct_skus = set(db.execute(text(
            "SELECT sku_id FROM supplier_products WHERE supplier_id='S014'"
        )).scalars())
        expected_component = db.execute(text(
            "SELECT component_sku FROM bill_of_materials ORDER BY component_sku LIMIT 1"
        )).scalar_one()
        expected_parents = set(db.execute(text(
            "SELECT parent_sku FROM bill_of_materials WHERE component_sku=:sku"
        ), {"sku": expected_component}).scalars())
        supplier = execute_graph_tool(db, provider, status, "get_supplier_dependencies",
            {"supplier_id": "S014"}, effective_date=date(2026, 10, 1))
        product = execute_graph_tool(db, provider, status, "get_product_dependencies",
            {"product_id": "SKU023"}, effective_date=date(2026, 10, 1))
        impact = execute_graph_tool(db, provider, status, "get_component_impact",
            {"component_id": expected_component}, effective_date=date(2026, 10, 1))
        alternative = execute_graph_tool(db, provider, status, "get_alternative_supplier_paths",
            {"product_id": "SKU023", "disrupted_supplier_id": "S014",
             "required_quantity": 30, "required_date": date(2026, 10, 5)},
            effective_date=date(2026, 10, 1))
    supplier_ids = {node["node_id"] for node in supplier["nodes"] if node["node_type"] == "Product"}
    assert direct_skus <= supplier_ids
    product_suppliers = {node["node_id"] for node in product["nodes"] if node["node_type"] == "Supplier"}
    assert {"S014", "S021"} <= product_suppliers
    impacted_ids = {path["node_ids"][-1] for path in impact["paths"]}
    assert expected_parents <= impacted_ids
    sql_items = alternative["sql_verification"]["items"]
    assert {item["supplier_id"] for item in sql_items if item["feasible"]} == {"S021"}
    assert alternative["evidence"]["source_type"] == "GRAPH"
    assert alternative["evidence"]["projection_version"] == 1
    assert alternative["evidence"]["source_record_references"]


def test_graph_api_entity_ambiguity_limits_and_signature_path(projection):
    settings, _, driver, _, _, _ = projection
    with TestClient(create_app(settings)) as client:
        status = client.get("/api/v1/retrieval/graph/status").json()
        assert status["state"] == "CURRENT"
        assert status["access_scope"] == "LOCAL_DEMO"
        tools = client.get("/api/v1/retrieval/graph/tools").json()["tools"]
        assert {tool["name"] for tool in tools} == {
            "get_supplier_dependencies", "get_product_dependencies", "get_component_impact",
            "get_warehouse_exposure", "get_alternative_supplier_paths", "get_dependency_path",
            "get_supplier_business_relationships",
        }
        result = client.post("/api/v1/retrieval/graph/execute", json={
            "tool_name": "get_dependency_path",
            "parameters": {"start_type": "SUPPLIER", "start_id": "S014",
                           "end_type": "PRODUCT", "end_id": "SKU023",
                           "max_hops": 1, "max_paths": 1},
        }).json()
        assert result["state"] == "SUCCESS"
        assert result["trace_id"] and result["latency_ms"] >= 0
        assert result["paths"][0]["relationship_types"] == ["SUPPLIES"]
        invalid = client.post("/api/v1/retrieval/graph/execute", json={
            "tool_name": "get_dependency_path",
            "parameters": {"start_type": "SUPPLIER", "start_id": "S014",
                           "end_type": "PRODUCT", "end_id": "SKU023", "max_hops": 4},
        }).json()
        assert invalid["state"] == "REJECTED_QUERY"
        assert invalid["error_classification"] == "INVALID_PARAMETERS"
        ambiguous = client.post("/api/v1/retrieval/graph/execute", json={
            "tool_name": "get_supplier_dependencies", "parameters": {"supplier_id": "Arbor"},
        }).json()
        assert ambiguous["state"] == "CLARIFICATION_REQUIRED"
        assert ambiguous["candidates"]
        unknown = client.post("/api/v1/retrieval/graph/execute", json={
            "tool_name": "arbitrary_cypher", "parameters": {"cypher": "MATCH (n) RETURN n"},
        }).json()
        assert unknown["state"] == "REJECTED_QUERY"
        assert unknown["error_classification"] == "UNKNOWN_TOOL"
        assert client.get("/api/v1/retrieval/sql/tools").status_code == 200


def test_stale_failed_unavailable_and_removed_relationship_states(projection):
    settings, engine, driver, snapshot, projector, _ = projection
    with engine.connect() as db:
        dataset = db.execute(text("SELECT max(dataset_version) FROM dataset_manifests")).scalar_one()
        operational = db.execute(text("SELECT coalesce(max(version),0) FROM operational_state WHERE status='CURRENT'")).scalar_one()
        missing_edge = snapshot.relationships[0]
    stale_job_id = f"GRAPH-STALE-{uuid4().hex}"
    with engine.begin() as db:
        db.execute(text("""
            INSERT INTO graph_projection_outbox(job_id,projection,requested_dataset_version,requested_operational_version,status,attempts,max_attempts)
            VALUES(:job,:projection,:dataset,:version,'PENDING',0,5)
        """), {"job": stale_job_id, "projection": settings.neo4j_projection_id,
               "dataset": dataset, "version": int(operational) + 1})
    assert graph_status(engine, driver, settings=settings)["state"] == "PENDING"
    with engine.begin() as db:
        db.execute(text("UPDATE graph_projection_outbox SET status='FAILED',attempts=5,max_attempts=5 WHERE job_id=:job"),
                   {"job": stale_job_id})
    assert graph_status(engine, driver, settings=settings)["state"] == "FAILED"
    with engine.begin() as db:
        db.execute(text("DELETE FROM graph_projection_outbox WHERE job_id=:job"), {"job": stale_job_id})
    with driver.session(database=settings.neo4j_database) as session:
        session.run("MATCH (p:SupplyLensGraphProjection {graph_projection:$projection}) SET p.operational_version=-1",
                    projection=settings.neo4j_projection_id).consume()
    assert graph_status(engine, driver, settings=settings)["state"] == "STALE"
    updated = type(snapshot)(snapshot.dataset_version, snapshot.operational_version + 1,
                             snapshot.nodes, snapshot.relationships[1:])
    changed = projector.project(updated)
    assert changed["relationship_count"] == len(snapshot.relationships) - 1
    with driver.session(database=settings.neo4j_database) as session:
        remaining = session.run("""
            MATCH ()-[r]->() WHERE r.graph_projection=$projection AND r.source_record_id=$source
            RETURN count(r)
        """, projection=settings.neo4j_projection_id,
             source=missing_edge.source_record_id).single()[0]
        graph_version = session.run("""
            MATCH (p:SupplyLensGraphProjection {graph_projection:$projection})
            RETURN p.operational_version AS version
        """, projection=settings.neo4j_projection_id).single()["version"]
    assert remaining == 0
    assert graph_version == snapshot.operational_version + 1

    unavailable = GraphDatabase.driver(
        "bolt://127.0.0.1:1", auth=("neo4j", settings.neo4j_password.get_secret_value()),
        connection_timeout=0.05,
    )
    try:
        assert graph_status(engine, unavailable, settings=settings)["state"] == "UNAVAILABLE"
    finally:
        unavailable.close()


def test_failed_graph_transaction_does_not_advance_projection(projection):
    settings, _, driver, snapshot, projector, first = projection
    missing_node = next(node for node in snapshot.nodes
                        if node.label == "Supplier" and node.canonical_id == "S014")
    malformed = type(snapshot)(snapshot.dataset_version, snapshot.operational_version + 1,
        tuple(node for node in snapshot.nodes if node != missing_node), snapshot.relationships)
    with pytest.raises(RuntimeError, match="counts do not match"):
        projector.project(malformed)
    with driver.session(database=settings.neo4j_database) as session:
        current = session.run("""
            MATCH (p:SupplyLensGraphProjection {graph_projection:$projection})
            RETURN p.projection_version AS projection_version,
                   p.operational_version AS operational_version
        """, projection=settings.neo4j_projection_id).single()
    assert current["projection_version"] == first["projection_version"]
    assert current["operational_version"] == snapshot.operational_version


def test_graph_queries_ignore_foreign_projection_relationships(projection):
    settings, _, driver, _, _, _ = projection
    foreign_projection = f"unrelated-{uuid4().hex}"
    with driver.session(database=settings.neo4j_database) as session:
        session.run("""
            MATCH (s:Supplier {supplier_id:'S014',graph_projection:$projection})
            MATCH (p:Product {sku_id:'SKU023',graph_projection:$projection})
            MERGE (s)-[r:SUPPLIES {graph_projection:$foreign,source_record_id:'foreign-edge'}]->(p)
            SET r.approved=true
        """, projection=settings.neo4j_projection_id, foreign=foreign_projection).consume()
    try:
        provider = GraphProvider(driver, projection_id=settings.neo4j_projection_id,
                                 database=settings.neo4j_database)
        result = provider.supplier_dependencies("S014")
        assert all(
            row["properties"].get("graph_projection") != foreign_projection
            for row in result["relationships"]
        )
        assert all(
            row["relationship_id"] != "SUPPLIES:foreign-edge"
            for row in result["relationships"]
        )
    finally:
        with driver.session(database=settings.neo4j_database) as session:
            session.run("""
                MATCH ()-[r:SUPPLIES {graph_projection:$foreign}]->() DELETE r
            """, foreign=foreign_projection).consume()


def test_event_outbox_updates_graph_version_and_supplier_status(projection):
    settings, engine, driver, snapshot, _, _ = projection
    with engine.begin() as db:
        event = apply_event(
            db, event_id=f"GRAPH-QA-{uuid4().hex[:12]}", event_type="SUPPLIER_RECOVERED",
            target_entity="S014", payload={},
            occurred_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
            graph_projection_id=settings.neo4j_projection_id,
        )
        graph_job = db.execute(text(
            "SELECT status FROM graph_projection_outbox WHERE event_id=:event"
        ), {"event": event["event_id"]}).scalar_one()
    assert graph_job == "PENDING"
    result = process_outbox(engine, graph_driver=driver, graph_settings=settings)
    assert result["graph_projection"]["completed"] >= 1
    current = graph_status(engine, driver, settings=settings)
    assert current["state"] == "CURRENT"
    assert current["canonical_operational_version"] > snapshot.operational_version
    provider = GraphProvider(driver, projection_id=settings.neo4j_projection_id,
                             database=settings.neo4j_database)
    assert provider.lookup_entity("SUPPLIER", "S014")["properties"]["status"] == "ACTIVE"
