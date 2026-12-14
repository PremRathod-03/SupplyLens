"""Fixed graph retrieval workflows with canonical entity resolution and SQL checks."""

import json
from hashlib import sha256
from time import perf_counter
from typing import Any

from pydantic import ValidationError
from sqlalchemy.engine import Connection

from app.graph_retrieval.provider import GraphProvider
from app.graph_retrieval.registry import GRAPH_TOOLS
from app.graph_retrieval.schemas import GraphEvidence
from app.structured_retrieval.entities import ENTITY_SPECS, resolve_entity
from app.structured_retrieval.tools import execute_tool


def _dedupe(rows: list[dict], keys: tuple[str, ...]) -> list[dict]:
    def freeze(value):
        if isinstance(value, (list, tuple)):
            return tuple(freeze(item) for item in value)
        if isinstance(value, dict):
            return tuple(sorted((key, freeze(item)) for key, item in value.items()))
        return value

    seen = set()
    result = []
    for row in rows:
        identity = tuple(freeze(row.get(key)) for key in keys)
        if identity not in seen:
            seen.add(identity)
            result.append(row)
    return result


def _resolve(db: Connection, entity_type: str, reference: str) -> dict:
    if entity_type not in ENTITY_SPECS:
        return {"state": "EMPTY_RESULT", "error_classification": "UNSUPPORTED_ENTITY_TYPE", "candidates": []}
    if entity_type == "CONTRACT" and ":" in reference:
        contract_id, version_text = reference.rsplit(":", 1)
        if not version_text.isdigit() or int(version_text) < 1:
            return {"state": "EMPTY_RESULT", "error_classification": "INVALID_REFERENCE", "candidates": []}
        return resolve_entity(db, entity_type, contract_id, int(version_text))
    return resolve_entity(db, entity_type, reference)


def _canonical_id(entity_type: str, resolved: dict) -> str:
    spec = ENTITY_SPECS[entity_type]
    row = resolved["candidates"][0]
    if entity_type == "CONTRACT":
        return f"{row[spec.id_column]}:{row[spec.version_column]}"
    return str(row[spec.id_column])


def _empty(tool_name: str, state: str, freshness: str, classification: str | None,
           candidates: list[dict] | None = None, limitations: list[str] | None = None) -> dict:
    return {
        "state": state, "tool_name": tool_name, "freshness_state": freshness,
        "nodes": [], "relationships": [], "paths": [], "evidence": None,
        "sql_verification": None, "candidates": candidates or [],
        "error_classification": classification, "limitations": limitations or [],
    }


def _build_evidence(tool_name: str, graph_result: dict, status: dict, limitations: list[str]) -> GraphEvidence | None:
    nodes = _dedupe(graph_result["nodes"], ("node_type", "node_id"))
    relationships = _dedupe(graph_result["relationships"], ("relationship_id",))
    paths = _dedupe(graph_result["paths"], ("node_ids", "relationship_ids"))
    if not nodes and not relationships and not paths:
        return None
    source_records = sorted({
        str(row["properties"].get("source_record_id"))
        for row in relationships if row["properties"].get("source_record_id")
    })
    related = sorted({
        (row["node_type"], row["node_id"])
        for row in nodes
    })
    stable = json.dumps({
        "tool": tool_name, "sources": source_records,
        "nodes": [(item[0], item[1]) for item in related],
        "dataset": status.get("projection_dataset_version"),
        "projection": status.get("projection_version"),
    }, sort_keys=True, separators=(",", ":"))
    return GraphEvidence(
        evidence_id="GRAPH-" + sha256(stable.encode()).hexdigest()[:24],
        tool_identity=tool_name,
        node_identifiers=[node["node_id"] for node in nodes],
        node_types=[node["node_type"] for node in nodes],
        relationship_identifiers=[row["relationship_id"] for row in relationships],
        relationship_types=[row["relationship_type"] for row in relationships],
        dependency_paths=[{
            "node_ids": path["node_ids"],
            "relationship_ids": path["relationship_ids"],
            "relationship_types": path["relationship_types"],
        } for path in paths],
        source_record_references=source_records,
        related_business_entities=[{"entity_type": item[0], "canonical_id": item[1]} for item in related],
        dataset_version=status.get("projection_dataset_version"),
        projection_version=status.get("projection_version"),
        freshness_state=status["state"],
        assumptions=[],
        limitations=limitations,
    )


def execute_graph_tool(
    db: Connection,
    provider: GraphProvider,
    status: dict,
    tool_name: str,
    raw_parameters: dict,
    *,
    effective_date,
) -> dict:
    started = perf_counter()
    definition = GRAPH_TOOLS.get(tool_name)
    if definition is None:
        return {**_empty(tool_name, "REJECTED_QUERY", status["state"], "UNKNOWN_TOOL"),
                "latency_ms": 0}
    try:
        # The registry chooses the concrete Pydantic model by tool name. Dynamic
        # dispatch is narrowed by the operation branches below.
        params: Any = definition.input_model.model_validate(raw_parameters)
    except ValidationError:
        return {**_empty(tool_name, "REJECTED_QUERY", status["state"], "INVALID_PARAMETERS"),
                "latency_ms": round((perf_counter() - started) * 1000, 3)}

    # Do not expose partial relationships from an unbuilt or stale projection.
    if status["state"] != "CURRENT":
        return {**_empty(tool_name, "STALE_SOURCE", status["state"], status["state"],
                          limitations=[f"Graph projection state is {status['state']}; results were withheld."]),
                "latency_ms": round((perf_counter() - started) * 1000, 3)}

    resolved_entities: dict[str, str] = {}
    references: list[tuple[str, str]] = []
    if tool_name == "get_supplier_dependencies":
        references = [("SUPPLIER", params.supplier_id)]
    elif tool_name in {"get_product_dependencies", "get_alternative_supplier_paths"}:
        references = [("PRODUCT", params.product_id)]
        if tool_name == "get_alternative_supplier_paths":
            references.append(("SUPPLIER", params.disrupted_supplier_id))
    elif tool_name == "get_component_impact":
        references = [("PRODUCT", params.component_id)]
    elif tool_name == "get_warehouse_exposure":
        references = [(params.entity_type, params.entity_id)]
    elif tool_name == "get_supplier_business_relationships":
        references = [("SUPPLIER", params.supplier_id)]
    else:
        references = [(params.start_type, params.start_id), (params.end_type, params.end_id)]

    for entity_type, reference in references:
        resolved = _resolve(db, entity_type, reference)
        if resolved["state"] != "SUCCESS":
            response_state = resolved["state"]
            if response_state == "CLARIFICATION_REQUIRED":
                response_state = "CLARIFICATION_REQUIRED"
            else:
                response_state = "EMPTY_RESULT"
            return {**_empty(tool_name, response_state, status["state"],
                              resolved.get("error_classification"), resolved.get("candidates", [])),
                    "latency_ms": round((perf_counter() - started) * 1000, 3)}
        resolved_entities[entity_type + ":" + reference] = _canonical_id(entity_type, resolved)

    result: dict[str, Any]
    sql_verification = None
    limitations: list[str] = []
    if tool_name == "get_supplier_dependencies":
        result = provider.supplier_dependencies(resolved_entities["SUPPLIER:" + params.supplier_id])
        limitations.append("A supplier-product association or BOM path does not establish inventory shortage or business loss.")
    elif tool_name == "get_product_dependencies":
        result = provider.product_dependencies(resolved_entities["PRODUCT:" + params.product_id])
    elif tool_name == "get_component_impact":
        result = provider.component_impact(resolved_entities["PRODUCT:" + params.component_id])
        limitations.append("Component paths show potential dependency only; they do not calculate operational impact.")
    elif tool_name == "get_warehouse_exposure":
        result = provider.warehouse_exposure(params.entity_type,
            resolved_entities[params.entity_type + ":" + params.entity_id])
        limitations.append("Warehouse exposure is based on canonical inventory-policy relationships; no quantity or loss is inferred.")
    elif tool_name == "get_alternative_supplier_paths":
        product_id = resolved_entities["PRODUCT:" + params.product_id]
        disrupted_supplier = resolved_entities["SUPPLIER:" + params.disrupted_supplier_id]
        result = provider.alternative_suppliers(product_id, disrupted_supplier)
        graph_candidates = {node["node_id"] for node in result["nodes"] if node["node_type"] == "Supplier"}
        try:
            sql = execute_tool(db, "get_alternative_suppliers", {
                "sku_id": product_id,
                "required_quantity": params.required_quantity,
                "required_date": params.required_date,
            }, effective_date=effective_date)
            sql_items = [item for item in sql["items"] if item.get("supplier_id") in graph_candidates]
            sql_verification = {
                "state": sql["state"], "tool_name": "get_alternative_suppliers",
                "items": sql_items,
                "evidence": [
                    item.model_dump(mode="json")
                    for item in sql["evidence"]
                    if any(ref in graph_candidates for ref in getattr(item, "related_entity_ids", {}).get("SUPPLIER", []))
                ],
                "warnings": sql.get("warnings", []),
            }
            sql_ids = {item.get("supplier_id") for item in sql_items}
            if graph_candidates - sql_ids:
                limitations.append("Some graph-connected candidates had no matching structured SQL candidate; feasibility is not asserted for them.")
        except Exception:
            sql_verification = {"state": "UNAVAILABLE", "tool_name": "get_alternative_suppliers", "items": [], "evidence": []}
            limitations.append("Structured SQL feasibility verification was unavailable; graph connectivity is not evidence of supplier feasibility.")
    elif tool_name == "get_dependency_path":
        start_id = resolved_entities[params.start_type + ":" + params.start_id]
        end_id = resolved_entities[params.end_type + ":" + params.end_id]
        if start_id == end_id:
            return {**_empty(tool_name, "REJECTED_QUERY", status["state"], "UNSUPPORTED_TRAVERSAL",
                              limitations=["Start and end entities must be distinct."]),
                    "latency_ms": round((perf_counter() - started) * 1000, 3)}
        result = provider.dependency_paths(params.start_type, start_id, params.end_type,
                                           end_id, params.max_hops, params.max_paths)
    else:
        result = provider.supplier_business_relationships(
            resolved_entities["SUPPLIER:" + params.supplier_id], params.limit
        )

    nodes = _dedupe(result["nodes"], ("node_type", "node_id"))
    relationships = _dedupe(result["relationships"], ("relationship_id",))
    paths = _dedupe(result["paths"], ("node_ids", "relationship_ids"))
    graph_result = {"nodes": nodes, "relationships": relationships, "paths": paths}
    state = "SUCCESS" if nodes or relationships or paths else "EMPTY_RESULT"
    evidence = _build_evidence(tool_name, graph_result, status, limitations)
    return {
        "state": state,
        "tool_name": tool_name,
        "freshness_state": status["state"],
        "nodes": nodes,
        "relationships": relationships,
        "paths": [{key: path[key] for key in ("node_ids", "relationship_ids", "relationship_types")} for path in paths],
        "evidence": evidence.model_dump(mode="json") if evidence else None,
        "sql_verification": sql_verification,
        "candidates": [],
        "error_classification": "NOT_FOUND" if state == "EMPTY_RESULT" else None,
        "limitations": limitations,
        "latency_ms": round((perf_counter() - started) * 1000, 3),
    }
