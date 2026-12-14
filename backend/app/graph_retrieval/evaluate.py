"""Independent, frozen graph retrieval evaluation from canonical SQL records.

Ground truth is constructed from PostgreSQL rows and explicit edge walks.  The
Neo4j projection and graph provider are never consulted while freezing labels.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from neo4j import GraphDatabase
from sqlalchemy import create_engine, text

from app.config import Settings
from app.graph_retrieval.canonical import CanonicalSnapshot, load_snapshot
from app.graph_retrieval.projector import GraphProjector
from app.graph_retrieval.sync import graph_status

DEFAULT_DATASET = Path(__file__).resolve().parents[3] / "evals" / "graph-phase5b.json"
MAX_DEPTH = 3


def _rows(db, query: str) -> list[dict[str, Any]]:
    return [dict(row) for row in db.execute(text(query)).mappings().all()]


def _read_canonical_records(db) -> dict[str, Any]:
    """Read each relevant source relation directly; do not import graph mapping."""
    suppliers = _rows(db, "SELECT supplier_id,name,status,region,procurement_category FROM suppliers ORDER BY supplier_id")
    products = _rows(db, "SELECT sku_id,name,category,product_type,unit_of_measure FROM products ORDER BY sku_id")
    warehouses = _rows(db, "SELECT warehouse_id,name,location,status FROM warehouses ORDER BY warehouse_id")
    contracts = _rows(db, "SELECT contract_id,version,supplier_id,valid_from,valid_until,status,delivery_terms,payment_terms,penalty_terms FROM contracts ORDER BY contract_id,version")
    orders = _rows(db, "SELECT po_id,supplier_id,order_date,currency,status FROM purchase_orders ORDER BY po_id")
    supply = _rows(db, "SELECT supplier_id,sku_id,approved,valid_from,valid_until,lead_time_days,minimum_order_quantity,available_capacity,capacity_period FROM supplier_products ORDER BY supplier_id,sku_id")
    bom = _rows(db, "SELECT parent_sku,component_sku,quantity_per_unit FROM bill_of_materials ORDER BY parent_sku,component_sku")
    stock = _rows(db, "SELECT sku_id,warehouse_id,safety_stock,reorder_point FROM inventory_policies ORDER BY sku_id,warehouse_id")
    contains = _rows(db, "SELECT po_id,po_line_id,sku_id,warehouse_id,ordered_qty,due_date,status FROM purchase_order_lines ORDER BY po_id,po_line_id")
    dataset = db.execute(text("SELECT max(dataset_version) FROM dataset_manifests")).scalar_one()
    operational = db.execute(text("SELECT coalesce(max(version),0) FROM operational_state WHERE status='CURRENT'")).scalar_one()

    nodes: set[tuple[str, str]] = set()
    product_types = {}
    for row in suppliers:
        nodes.add(("SUPPLIER", str(row["supplier_id"])))
    for row in products:
        node = ("PRODUCT", str(row["sku_id"]))
        nodes.add(node)
        product_types[node[1]] = row["product_type"]
    for row in warehouses:
        nodes.add(("WAREHOUSE", str(row["warehouse_id"])))
    for row in contracts:
        nodes.add(("CONTRACT", f"{row['contract_id']}:{row['version']}"))
    for row in orders:
        nodes.add(("PURCHASE_ORDER", str(row["po_id"])))

    edges: list[dict[str, Any]] = []
    for row in supply:
        edges.append({"type": "SUPPLIES", "source": f"{row['supplier_id']}:{row['sku_id']}",
                      "start": ("SUPPLIER", str(row["supplier_id"])), "end": ("PRODUCT", str(row["sku_id"])), "row": row})
    for row in bom:
        edges.append({"type": "COMPONENT_OF", "source": f"{row['parent_sku']}:{row['component_sku']}",
                      "start": ("PRODUCT", str(row["component_sku"])), "end": ("PRODUCT", str(row["parent_sku"])), "row": row})
    for row in stock:
        edges.append({"type": "STOCKED_AT", "source": f"{row['sku_id']}:{row['warehouse_id']}",
                      "start": ("PRODUCT", str(row["sku_id"])), "end": ("WAREHOUSE", str(row["warehouse_id"])), "row": row})
    for row in contracts:
        contract_id = f"{row['contract_id']}:{row['version']}"
        edges.append({"type": "HAS_CONTRACT", "source": contract_id,
                      "start": ("SUPPLIER", str(row["supplier_id"])), "end": ("CONTRACT", contract_id), "row": row})
    for row in orders:
        edges.append({"type": "ISSUED_TO", "source": str(row["po_id"]),
                      "start": ("PURCHASE_ORDER", str(row["po_id"])), "end": ("SUPPLIER", str(row["supplier_id"])), "row": row})
    for row in contains:
        edges.append({"type": "CONTAINS", "source": str(row["po_line_id"]),
                      "start": ("PURCHASE_ORDER", str(row["po_id"])), "end": ("PRODUCT", str(row["sku_id"])), "row": row})

    return {"dataset_version": str(dataset), "operational_version": int(operational),
            "nodes": nodes, "product_types": product_types, "suppliers": suppliers,
            "products": products, "warehouses": warehouses, "contracts": contracts,
            "orders": orders, "supply": supply, "bom": bom, "stock": stock,
            "contains": contains, "edges": edges}


def _node_key(node: tuple[str, str]) -> str:
    return f"{node[0]}:{node[1]}"


def _edge_key(edge: dict[str, Any]) -> str:
    return f"{edge['type']}:{edge['source']}"


def _path(edges: list[dict[str, Any]], start: tuple[str, str] | None = None) -> dict[str, Any]:
    ordered_nodes = [edges[0]["start"]] if start is None else [start]
    for edge in edges:
        ordered_nodes.append(edge["end"])
    return {"node_ids": [node[1] for node in ordered_nodes],
            "relationship_ids": [_edge_key(edge) for edge in edges],
            "relationship_types": [edge["type"] for edge in edges]}


def _walk(start: tuple[str, str], adjacency: dict[tuple[str, str], list[dict[str, Any]]],
          *, max_depth: int = MAX_DEPTH, end_predicate=None) -> list[list[dict[str, Any]]]:
    found: list[list[dict[str, Any]]] = []

    def visit(node, path, seen_relationships):
        if path and (end_predicate is None or end_predicate(node)):
            found.append(path)
        if len(path) >= max_depth:
            return
        for edge in adjacency.get(node, []):
            key = _edge_key(edge)
            if key not in seen_relationships:
                visit(edge["end"], [*path, edge], {*seen_relationships, key})

    visit(start, [], set())
    return found


def _paths_to(target: tuple[str, str], reverse: dict[tuple[str, str], list[dict[str, Any]]],
              *, max_depth: int = MAX_DEPTH) -> list[list[dict[str, Any]]]:
    """Enumerate directed source-to-target paths by walking a reversed adjacency."""
    result = []

    def visit(node, reversed_path, used):
        if reversed_path:
            result.append(list(reversed(reversed_path)))
        if len(reversed_path) >= max_depth:
            return
        for edge in reverse.get(node, []):
            key = _edge_key(edge)
            if key not in used:
                visit(edge["start"], [*reversed_path, edge], {*used, key})

    visit(target, [], set())
    return result


def _expected_for_tool(data: dict[str, Any], name: str, params: dict[str, Any],
                       reference_date: date) -> dict[str, Any]:
    edges = data["edges"]
    directed = defaultdict(list)
    incoming = defaultdict(list)
    for edge in edges:
        directed[edge["start"]].append(edge)
        incoming[edge["end"]].append(edge)
    selected_nodes: set[tuple[str, str]] = set()
    selected_edges: dict[str, dict[str, Any]] = {}
    selected_paths: dict[str, dict[str, Any]] = {}

    def add_edges(rows):
        for edge in rows:
            selected_edges[_edge_key(edge)] = edge
            selected_nodes.update((edge["start"], edge["end"]))

    def add_path(path_edges, initial_node=None):
        if not path_edges:
            return
        path = _path(path_edges, initial_node)
        selected_paths[json.dumps(path, sort_keys=True)] = path
        add_edges(path_edges)
        selected_nodes.add(initial_node or path_edges[0]["start"])

    if name == "get_supplier_dependencies":
        supplier = ("SUPPLIER", params["supplier_id"])
        for edge in directed[supplier]:
            if edge["type"] != "SUPPLIES":
                continue
            add_path([edge])
            all_downstream = _walk(edge["end"], directed, end_predicate=lambda node: node[0] == "PRODUCT" and data["product_types"].get(node[1]) == "FINISHED_PRODUCT")
            for walk in all_downstream:
                if all(item["type"] == "COMPONENT_OF" for item in walk):
                    add_path([edge, *walk], supplier)

    elif name == "get_product_dependencies":
        root = ("PRODUCT", params["product_id"])
        selected_nodes.add(root)
        supplier_edges = [edge for edge in incoming[root] if edge["type"] == "SUPPLIES"]
        add_edges(supplier_edges)
        for walk in _paths_to(root, incoming):
            if all(item["type"] == "COMPONENT_OF" for item in walk):
                add_path(walk)
        related_products = {root}
        for walk in _paths_to(root, incoming):
            if all(item["type"] == "COMPONENT_OF" for item in walk):
                related_products.add(walk[0]["start"])
        for product in related_products:
            add_edges(edge for edge in directed[product] if edge["type"] == "STOCKED_AT")

    elif name == "get_component_impact":
        component = ("PRODUCT", params["component_id"])
        for walk in _walk(component, directed, end_predicate=lambda node: node[0] == "PRODUCT" and data["product_types"].get(node[1]) == "FINISHED_PRODUCT"):
            if all(edge["type"] == "COMPONENT_OF" for edge in walk):
                add_path(walk)

    elif name == "get_warehouse_exposure":
        entity = (params["entity_type"], params["entity_id"])
        roots: list[tuple[tuple[str, str], dict[str, Any] | None, list[dict[str, Any]]]] = []
        if entity[0] == "SUPPLIER":
            for supply_edge in directed[entity]:
                if supply_edge["type"] != "SUPPLIES":
                    continue
                paths = [path for path in _walk(supply_edge["end"], directed)
                         if all(edge["type"] == "COMPONENT_OF" for edge in path)]
                if paths:
                    roots.extend((path[-1]["end"], supply_edge, path) for path in paths)
                else:
                    roots.append((supply_edge["end"], supply_edge, []))
        else:
            paths = [path for path in _walk(entity, directed)
                     if all(edge["type"] == "COMPONENT_OF" for edge in path)]
            roots = [(path[-1]["end"], None, path) for path in paths] if paths else [(entity, None, [])]
        for product, supply_edge, dependency_path in roots:
            for stock_edge in directed[product]:
                if stock_edge["type"] != "STOCKED_AT":
                    continue
                path_edges = ([supply_edge] if supply_edge else []) + dependency_path + [stock_edge]
                add_path(path_edges, entity if supply_edge else (dependency_path[0]["start"] if dependency_path else entity))

    elif name == "get_alternative_supplier_paths":
        product = ("PRODUCT", params["product_id"])
        for edge in incoming[product]:
            if edge["type"] == "SUPPLIES" and edge["row"]["approved"] and edge["start"][1] != params["disrupted_supplier_id"]:
                add_path([edge])
        required_date = date.fromisoformat(params["required_date"])
        quantity = int(params["required_quantity"])
        supplier_by_id = {str(row["supplier_id"]): row for row in data["suppliers"]}
        contracts_by_supplier = defaultdict(list)
        for contract in data["contracts"]:
            if contract["status"] == "ACTIVE" and contract["valid_from"] <= required_date <= contract["valid_until"]:
                contracts_by_supplier[str(contract["supplier_id"])].append(contract)
        feasible = []
        for edge in incoming[product]:
            rel = edge["row"]
            supplier_id = edge["start"][1]
            if edge["type"] != "SUPPLIES" or not rel["approved"]:
                continue
            delivery = reference_date + timedelta(days=int(rel["lead_time_days"]))
            if (supplier_id != params["disrupted_supplier_id"]
                    and supplier_by_id[supplier_id]["status"] == "ACTIVE"
                    and rel["valid_from"] <= required_date <= rel["valid_until"]
                    and quantity >= int(rel["minimum_order_quantity"])
                    and quantity <= int(rel["available_capacity"])
                    and delivery <= required_date and contracts_by_supplier[supplier_id]):
                feasible.append(supplier_id)
        data["last_expected_sql_feasible"] = sorted(feasible)

    elif name == "get_dependency_path":
        start = (params["start_type"], params["start_id"])
        end = (params["end_type"], params["end_id"])
        for edge in edges:
            if {edge["start"], edge["end"]} == {start, end}:
                add_path([edge], start)

    elif name == "get_supplier_business_relationships":
        supplier = ("SUPPLIER", params["supplier_id"])
        selected_nodes.add(supplier)
        limit = params["limit"]
        product_edges = [edge for edge in directed[supplier] if edge["type"] == "SUPPLIES"][:limit]
        contract_edges = [edge for edge in directed[supplier] if edge["type"] == "HAS_CONTRACT"][:limit]
        orders = [edge for edge in incoming[supplier] if edge["type"] == "ISSUED_TO"]
        orders.sort(key=lambda edge: edge["start"][1])
        order_rows: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        contains_by_order = defaultdict(list)
        for edge in edges:
            if edge["type"] == "CONTAINS":
                contains_by_order[edge["start"][1]].append(edge)
        for issue in orders:
            contained = sorted(contains_by_order[issue["start"][1]], key=lambda edge: edge["end"][1])
            if contained:
                order_rows.extend((issue, contains) for contains in contained)
            else:
                order_rows.append((issue, None))
        order_rows = order_rows[:limit]
        for edge in [*product_edges, *contract_edges]:
            add_path([edge])
        for issue, contains_edge in order_rows:
            add_path([issue])
            if contains_edge:
                add_path([contains_edge])

    expected_state = "SUCCESS" if selected_nodes or selected_edges or selected_paths else "EMPTY_RESULT"
    return {"expected_state": expected_state,
            "expected_nodes": sorted(_node_key(node) for node in selected_nodes),
            "expected_relationships": sorted(selected_edges),
            "expected_paths": sorted(selected_paths.values(), key=lambda path: json.dumps(path, sort_keys=True)),
            "expected_sql_feasible_supplier_ids": data.pop("last_expected_sql_feasible", None)}


def _case(data, name: str, params: dict[str, Any], reference_date: date, case_id: str) -> dict[str, Any]:
    return {"case_id": case_id, "tool_name": name, "parameters": params,
            **_expected_for_tool(data, name, params, reference_date)}


def freeze_dataset(engine, *, reference_date: date) -> dict[str, Any]:
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as db:
        data = _read_canonical_records(db)

    cases = []
    suppliers_with_edges = sorted({edge["start"][1] for edge in data["edges"] if edge["type"] == "SUPPLIES"})
    products_with_edges = sorted({edge["start"][1] for edge in data["edges"] if edge["type"] == "COMPONENT_OF"})
    product_ids = sorted({edge["end"][1] for edge in data["edges"] if edge["type"] in {"SUPPLIES", "STOCKED_AT"}})
    supplier_cases = list(dict.fromkeys(["S014", *suppliers_with_edges]))[:8]
    product_cases = list(dict.fromkeys(["SKU023", *product_ids]))[:8]
    for index, supplier in enumerate(supplier_cases, 1):
        cases.append(_case(data, "get_supplier_dependencies", {"supplier_id": supplier}, reference_date, f"supplier_dependencies_{index:02}"))
    for index, product in enumerate(product_cases, 1):
        cases.append(_case(data, "get_product_dependencies", {"product_id": product}, reference_date, f"product_dependencies_{index:02}"))
    component_cases = list(dict.fromkeys(["CMP008", *products_with_edges]))[:4]
    for index, product in enumerate(component_cases, 1):
        cases.append(_case(data, "get_component_impact", {"component_id": product}, reference_date, f"component_impact_{index:02}"))
    exposure_specs = [("SUPPLIER", "S014")]
    exposure_specs.extend(("SUPPLIER", value) for value in suppliers_with_edges if value != "S014")
    exposure_specs.extend([("PRODUCT", "SKU023")])
    exposure_specs.extend(("PRODUCT", value) for value in product_ids if value != "SKU023")
    for index, (entity_type, entity_id) in enumerate(exposure_specs[:4], 1):
        cases.append(_case(data, "get_warehouse_exposure", {"entity_type": entity_type, "entity_id": entity_id}, reference_date, f"warehouse_exposure_{index:02}"))
    cases.append(_case(data, "get_alternative_supplier_paths", {
        "product_id": "SKU023", "disrupted_supplier_id": "S014", "required_quantity": 30,
        "required_date": "2026-10-05",
    }, reference_date, "alternative_supplier_signature"))
    direct_pairs = [(edge["start"][1], edge["end"][1]) for edge in data["edges"] if edge["type"] == "SUPPLIES"]
    direct_pairs = list(dict.fromkeys([("S014", "SKU023"), *direct_pairs]))[:5]
    for index, (supplier, product) in enumerate(direct_pairs, 1):
        cases.append(_case(data, "get_dependency_path", {
            "start_type": "SUPPLIER", "start_id": supplier, "end_type": "PRODUCT", "end_id": product,
            "max_hops": 1, "max_paths": 100,
        }, reference_date, f"dependency_path_{index:02}"))
    cases.append(_case(data, "get_supplier_business_relationships", {"supplier_id": "S014", "limit": 50}, reference_date, "supplier_business_relationships_signature"))

    # Entity resolution, validation, query-limit and public-surface negative cases.
    cases.extend([
        {"case_id": "missing_supplier", "tool_name": "get_supplier_dependencies", "parameters": {"supplier_id": "S999999"},
         "expected_state": "EMPTY_RESULT", "expected_resolution_state": "EMPTY_RESULT", "expected_nodes": [], "expected_relationships": [], "expected_paths": []},
        {"case_id": "ambiguous_supplier", "tool_name": "get_supplier_dependencies", "parameters": {"supplier_id": "Arbor"},
         "expected_state": "CLARIFICATION_REQUIRED", "expected_resolution_state": "CLARIFICATION_REQUIRED", "expected_nodes": [], "expected_relationships": [], "expected_paths": []},
        {"case_id": "max_hops_rejected", "tool_name": "get_dependency_path", "parameters": {"start_type": "SUPPLIER", "start_id": "S014", "end_type": "PRODUCT", "end_id": "SKU023", "max_hops": 4},
         "expected_state": "REJECTED_QUERY", "expected_nodes": [], "expected_relationships": [], "expected_paths": []},
        {"case_id": "max_paths_rejected", "tool_name": "get_dependency_path", "parameters": {"start_type": "SUPPLIER", "start_id": "S014", "end_type": "PRODUCT", "end_id": "SKU023", "max_hops": 1, "max_paths": 101},
         "expected_state": "REJECTED_QUERY", "expected_nodes": [], "expected_relationships": [], "expected_paths": []},
        {"case_id": "raw_cypher_rejected", "tool_name": "arbitrary_cypher", "parameters": {"cypher": "MATCH (n) RETURN n"},
         "expected_state": "REJECTED_QUERY", "expected_nodes": [], "expected_relationships": [], "expected_paths": []},
    ])

    state_cases = [
        {"case_id": "projection_current", "expected_state": "CURRENT"},
        {"case_id": "projection_pending", "expected_state": "PENDING"},
        {"case_id": "projection_stale", "expected_state": "STALE"},
        {"case_id": "projection_failed", "expected_state": "FAILED"},
        {"case_id": "projection_unavailable", "expected_state": "UNAVAILABLE"},
        {"case_id": "relationship_update_removes_superseded_edge", "expected_state": "STALE"},
    ]
    return {"dataset_name": "SupplyLens Phase 5B deterministic graph retrieval evaluation",
            "ground_truth_source": "Direct canonical PostgreSQL rows and independent explicit edge/path calculations; no Neo4j results used to label cases.",
            "dataset_version": data["dataset_version"], "operational_version": data["operational_version"],
            "reference_date": reference_date.isoformat(), "case_count": len(cases),
            "cases": cases, "state_cases": state_cases}


def _signature_path(path: dict[str, Any]) -> str:
    return json.dumps({"node_ids": path.get("node_ids", []),
                       "relationship_ids": path.get("relationship_ids", []),
                       "relationship_types": path.get("relationship_types", [])}, sort_keys=True)


def _api_node_key(row: dict[str, Any]) -> str:
    label = row["node_type"]
    normalized = {"PurchaseOrder": "PURCHASE_ORDER"}.get(label, label.upper())
    return f"{normalized}:{row['node_id']}"


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int((len(ordered) - 1) * fraction))], 3)


def _run_state_cases(engine, driver, settings: Settings, dataset: dict[str, Any]) -> list[dict[str, Any]]:
    projection_id = f"phase5b-eval-{uuid4().hex}"
    scoped_settings = settings.model_copy(update={"neo4j_projection_id": projection_id})
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as db:
        snapshot = load_snapshot(db)
    projector = GraphProjector(driver, projection_id=projection_id, database=settings.neo4j_database,
        batch_size=settings.neo4j_batch_size, timeout_seconds=settings.neo4j_sync_timeout)
    projector.project(snapshot)
    state_results = []
    try:
        state_results.append({"case_id": "projection_current", "observed_state": graph_status(engine, driver, settings=scoped_settings)["state"]})
        job_id = f"GRAPH-EVAL-{uuid4().hex}"
        with engine.begin() as db:
            db.execute(text("""INSERT INTO graph_projection_outbox(job_id,projection,requested_dataset_version,
                requested_operational_version,status,attempts,max_attempts) VALUES(:job,:projection,:dataset,:version,'PENDING',0,5)"""),
                {"job": job_id, "projection": projection_id, "dataset": snapshot.dataset_version,
                 "version": snapshot.operational_version + 1})
        state_results.append({"case_id": "projection_pending", "observed_state": graph_status(engine, driver, settings=scoped_settings)["state"]})
        with engine.begin() as db:
            db.execute(text("UPDATE graph_projection_outbox SET status='FAILED',attempts=5 WHERE job_id=:job"), {"job": job_id})
        state_results.append({"case_id": "projection_failed", "observed_state": graph_status(engine, driver, settings=scoped_settings)["state"]})
        with engine.begin() as db:
            db.execute(text("DELETE FROM graph_projection_outbox WHERE job_id=:job"), {"job": job_id})
        with driver.session(database=settings.neo4j_database) as session:
            session.run("MATCH (p:SupplyLensGraphProjection {graph_projection:$projection}) SET p.operational_version=-1", projection=projection_id).consume()
        state_results.append({"case_id": "projection_stale", "observed_state": graph_status(engine, driver, settings=scoped_settings)["state"]})
        unavailable = GraphDatabase.driver("bolt://127.0.0.1:1", auth=("neo4j", settings.neo4j_password.get_secret_value()), connection_timeout=0.05)
        try:
            state_results.append({"case_id": "projection_unavailable", "observed_state": graph_status(engine, unavailable, settings=scoped_settings)["state"]})
        finally:
            unavailable.close()
        if snapshot.relationships:
            reduced = CanonicalSnapshot(snapshot.dataset_version, snapshot.operational_version + 1,
                snapshot.nodes, snapshot.relationships[1:])
            updated = projector.project(reduced)
            state = graph_status(engine, driver, settings=scoped_settings)["state"]
            with driver.session(database=settings.neo4j_database) as session:
                removed = session.run("MATCH ()-[r]->() WHERE r.graph_projection=$projection AND r.source_record_id=$source RETURN count(r) AS count",
                    projection=projection_id, source=snapshot.relationships[0].source_record_id).single()["count"]
            ok = int(removed) == 0 and updated["relationship_count"] == len(snapshot.relationships) - 1
            state_results.append({"case_id": "relationship_update_removes_superseded_edge",
                                  "observed_state": state if ok else "FAILED"})
    finally:
        with engine.begin() as db:
            db.execute(text("DELETE FROM graph_projection_outbox WHERE projection=:projection"), {"projection": projection_id})
            db.execute(text("DELETE FROM graph_projection_state WHERE projection=:projection"), {"projection": projection_id})
        with driver.session(database=settings.neo4j_database) as session:
            session.run("MATCH ()-[r]->() WHERE r.graph_projection=$projection DELETE r", projection=projection_id).consume()
            session.run("MATCH (n) WHERE n.graph_projection=$projection AND NOT EXISTS { MATCH (n)--() } DELETE n", projection=projection_id).consume()
    return state_results


def run_dataset(path: Path, settings: Settings) -> dict[str, Any]:
    dataset = json.loads(path.read_text())
    engine = create_engine(settings.database_url, pool_size=4, max_overflow=2)
    from app.main import create_app

    application = create_app(settings)
    client = TestClient(application)
    observations = []
    latencies = []
    try:
        with client:
            for case in dataset["cases"]:
                response = client.post("/api/v1/retrieval/graph/execute", json={
                    "tool_name": case["tool_name"], "parameters": case["parameters"]})
                body = response.json()
                latencies.append(float(body.get("latency_ms", 0)))
                observed_nodes = sorted({_api_node_key(row) for row in body.get("nodes", [])})
                observed_relationships = sorted({row["relationship_id"] for row in body.get("relationships", [])})
                observed_paths = sorted({_signature_path(row) for row in body.get("paths", [])})
                expected_paths = sorted(_signature_path(row) for row in case.get("expected_paths", []))
                state_ok = body.get("state") == case["expected_state"]
                if case.get("expected_resolution_state"):
                    state_ok = state_ok and body.get("state") == case["expected_resolution_state"]
                if case.get("case_id") == "ambiguous_supplier":
                    state_ok = state_ok and bool(body.get("candidates"))
                nodes_ok = observed_nodes == case.get("expected_nodes", [])
                rels_ok = observed_relationships == case.get("expected_relationships", [])
                paths_ok = observed_paths == expected_paths
                provenance_ok = True
                if body.get("state") == "SUCCESS":
                    evidence = body.get("evidence") or {}
                    source_refs = set(evidence.get("source_record_references", []))
                    relation_sources = {value.split(":", 1)[1] for value in observed_relationships}
                    provenance_ok = evidence.get("source_type") == "GRAPH" and relation_sources <= source_refs
                sql_ok = True
                expected_feasible = case.get("expected_sql_feasible_supplier_ids")
                if expected_feasible is not None:
                    verification = body.get("sql_verification") or {}
                    observed_feasible = sorted(item["supplier_id"] for item in verification.get("items", []) if item.get("feasible"))
                    sql_ok = verification.get("state") in {"SUCCESS", "EMPTY_RESULT"} and observed_feasible == expected_feasible
                observations.append({"case_id": case["case_id"], "http_status": response.status_code,
                    "state_ok": state_ok, "node_set_exact": nodes_ok, "relationship_set_exact": rels_ok,
                    "path_set_exact": paths_ok, "provenance_ok": provenance_ok, "sql_verification_ok": sql_ok,
                    "node_true_positive": len(set(observed_nodes) & set(case.get("expected_nodes", []))),
                    "relationship_true_positive": len(set(observed_relationships) & set(case.get("expected_relationships", []))),
                    "expected_node_count": len(case.get("expected_nodes", [])),
                    "expected_relationship_count": len(case.get("expected_relationships", [])),
                    "sql_verification_applicable": case.get("expected_sql_feasible_supplier_ids") is not None,
                    "observed_node_count": len(observed_nodes), "observed_relationship_count": len(observed_relationships),
                    "observed_path_count": len(observed_paths), "latency_ms": round(float(body.get("latency_ms", 0)), 3)})
            connections = getattr(application.state, "db")
            state_observations = _run_state_cases(engine, connections.graph, settings, dataset)
    finally:
        engine.dispose()

    expected_states = {case["case_id"]: case["expected_state"] for case in dataset["state_cases"]}
    for observation in state_observations:
        observation["expected_state"] = expected_states[observation["case_id"]]
        observation["passed"] = observation["observed_state"] == observation["expected_state"]

    node_tp = sum(item["node_true_positive"] for item in observations)
    rel_tp = sum(item["relationship_true_positive"] for item in observations)
    node_expected = sum(item["expected_node_count"] for item in observations)
    rel_expected = sum(item["expected_relationship_count"] for item in observations)
    node_observed = sum(item["observed_node_count"] for item in observations)
    rel_observed = sum(item["observed_relationship_count"] for item in observations)
    paths_expected_cases = [case for case in dataset["cases"] if case.get("expected_paths") is not None]
    sql_observations = [item for item in observations if item["sql_verification_applicable"]]
    rejected_observations = [item for item in observations if item["case_id"].endswith("rejected") or item["case_id"].startswith("max_")]
    empty_observations = [item for case, item in zip(dataset["cases"], observations) if case["expected_state"] == "EMPTY_RESULT"]
    successful = sum(item["state_ok"] and item["node_set_exact"] and item["relationship_set_exact"] and item["path_set_exact"] and item["provenance_ok"] and item["sql_verification_ok"] for item in observations)
    return {"dataset_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "case_count": len(observations), "cases_passed": successful,
            "cases_failed": len(observations) - successful,
            "entity_resolution_accuracy": round(sum(item["state_ok"] for item in observations) / max(1, len(observations)), 4),
            "node_precision": round(node_tp / max(1, node_observed), 4),
            "node_recall": round(node_tp / max(1, node_expected), 4),
            "relationship_precision": round(rel_tp / max(1, rel_observed), 4),
            "relationship_recall": round(rel_tp / max(1, rel_expected), 4),
            "node_retrieval_exact_accuracy": round(sum(item["node_set_exact"] for item in observations) / max(1, len(observations)), 4),
            "relationship_retrieval_exact_accuracy": round(sum(item["relationship_set_exact"] for item in observations) / max(1, len(observations)), 4),
            "exact_path_accuracy": round(sum(item["path_set_exact"] for item in observations) / max(1, len(paths_expected_cases)), 4),
            "dependency_exposure_accuracy": round(sum(item["path_set_exact"] for case, item in zip(dataset["cases"], observations) if case["tool_name"] in {"get_supplier_dependencies", "get_component_impact", "get_warehouse_exposure"}) / max(1, sum(case["tool_name"] in {"get_supplier_dependencies", "get_component_impact", "get_warehouse_exposure"} for case in dataset["cases"])), 4),
            "evidence_provenance_accuracy": round(sum(item["provenance_ok"] for item in observations) / max(1, len(observations)), 4),
            "sql_feasibility_accuracy": round(sum(item["sql_verification_ok"] for item in sql_observations) / max(1, len(sql_observations)), 4),
            "empty_result_accuracy": round(sum(item["state_ok"] and item["node_set_exact"] and item["relationship_set_exact"] for item in empty_observations) / max(1, len(empty_observations)), 4),
            "query_limit_enforcement": all(item["state_ok"] for item in rejected_observations),
            "freshness_state_accuracy": round(sum(item["observed_state"] == item["expected_state"] for item in state_observations) / max(1, len(state_observations)), 4),
            "state_cases": state_observations,
            "latency_sample_count": len(latencies),
            "latency_p50_ms": _percentile(latencies, 0.50), "latency_p95_ms": _percentile(latencies, 0.95),
            "observations": observations,
            "notes": "Manual fixed-tool evaluation; not natural-language intent routing accuracy."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--freeze", action="store_true", help="Create frozen case labels from canonical PostgreSQL rows.")
    mode.add_argument("--run", action="store_true", help="Run frozen cases through the typed graph API.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    settings = Settings()
    if args.freeze:
        engine = create_engine(settings.database_url)
        try:
            dataset = freeze_dataset(engine, reference_date=settings.dataset_reference_date)
        finally:
            engine.dispose()
        args.dataset.parent.mkdir(parents=True, exist_ok=True)
        args.dataset.write_text(json.dumps(dataset, indent=2, default=str) + "\n")
        print(json.dumps({"dataset": str(args.dataset), "case_count": dataset["case_count"],
                          "sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest()}, indent=2))
        return
    result = run_dataset(args.dataset, settings)
    serialized = json.dumps(result, indent=2)
    if args.output:
        args.output.write_text(serialized + "\n")
    print(serialized)


if __name__ == "__main__":
    main()
