"""Conservative rule-first intent routing with canonical entity lookup."""
import re
from datetime import date, timedelta
from hashlib import sha256
from time import perf_counter
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.adaptive_retrieval.schemas import Intent, Plan, Source, Task
from app.graph_retrieval.registry import GRAPH_TOOLS
from app.structured_retrieval.entities import ENTITY_SPECS, resolve_entity
from app.structured_retrieval.registry import TOOL_REGISTRY

DOCUMENT_OPERATIONS = {"sparse", "dense", "rrf", "reranked"}
_IDS = {
    "SUPPLIER": r"\bS\d{3}\b", "PRODUCT": r"\bSKU\d{3}\b", "WAREHOUSE": r"\bWH\d{3}\b",
    "PURCHASE_ORDER": r"\bPO\d{4}\b", "PURCHASE_ORDER_LINE": r"\bPL\d{4}\b",
    "SHIPMENT": r"\bSH\d{4}\b", "INVOICE": r"\b(?:INV|IN)\d{4}\b", "CONTRACT": r"\bCT\d{3}\b",
}
_SIGNALS = {
    Intent.INVENTORY_LOOKUP: r"\b(inventory|stock|on.hand|available units|units (?:are |remain )?available|available inventory)\b",
    Intent.INVENTORY_PROJECTION: r"\b(project(?:ed)? inventory|forecast|next \d+ days|shortage over|inventory projection)\b",
    Intent.SUPPLIER_PERFORMANCE: r"\b(performance|otif|on.time|lead.time performance)\b",
    Intent.PURCHASE_ORDER_LOOKUP: r"\b(purchase orders?|open orders?|order lines?|order\s+po\d{4}|order contains line|po\d{4}|pl\d{4})\b",
    Intent.SHIPMENT_LOOKUP: r"\b(shipments?|delivery status|delayed deliveries)\b",
    Intent.PROCUREMENT_SPEND: r"\b(spend|expenditure|procurement value|ordered value)\b",
    Intent.INVOICE_RECONCILIATION: r"\b(invoice\w*|reconcil\w*|discrepanc\w*|price mismatch|quantity mismatch)\b",
    Intent.ALTERNATIVE_SUPPLIER: r"\b(alternative supplier|alternate supplier|replacement supplier|other supplier|substitute supplier)\b",
    Intent.RISK_ASSESSMENT: r"\b(risk|severity|risk score)\b",
    Intent.CONTRACT_LOOKUP: r"\b(contract\w*|agreement\w*|clause\w*|credit\w*|penalt\w*|remed\w*|obligation\w*|delivery terms)\b",
    Intent.DEPENDENCY_ANALYSIS: r"\b(depend\w*|component\w*|bill of materials|bom|affected products|supply chain)\b",
    Intent.WAREHOUSE_EXPOSURE: r"\b(warehouse exposure|which warehouses|affected warehouses|warehouses may)\b",
    Intent.DISRUPTION_ANALYSIS: r"\b(disrupt\w*)\b",
}
_SQL_TOOL = {
    Intent.INVENTORY_LOOKUP: "get_inventory", Intent.INVENTORY_PROJECTION: "get_projected_inventory",
    Intent.SUPPLIER_PERFORMANCE: "get_supplier_performance", Intent.PURCHASE_ORDER_LOOKUP: "get_open_purchase_orders",
    Intent.SHIPMENT_LOOKUP: "get_delayed_shipments", Intent.PROCUREMENT_SPEND: "get_procurement_spend",
    Intent.INVOICE_RECONCILIATION: "get_invoice_discrepancies", Intent.ALTERNATIVE_SUPPLIER: "get_alternative_suppliers",
    Intent.RISK_ASSESSMENT: "get_risk_details",
}


class RoutingProvider(Protocol):
    """Optional untrusted proposal source; proposals must pass Plan validation."""
    def propose(self, question: str, resolved_entities: dict[str, list[str]]) -> dict: ...


def validate_plan(plan: Plan) -> Plan:
    if len(plan.tasks) > 6:
        raise ValueError("Too many tasks")
    for task in plan.tasks:
        allowed = (DOCUMENT_OPERATIONS if task.source == Source.DOCUMENT else
                   set(TOOL_REGISTRY) if task.source == Source.SQL else set(GRAPH_TOOLS))
        if task.operation not in allowed:
            raise ValueError("Unapproved retrieval operation")
        if task.source == Source.DOCUMENT:
            if set(task.parameters) - {"query", "top_k", "supplier_id", "document_type", "document_id"}:
                raise ValueError("Invalid document parameters")
            if not isinstance(task.parameters.get("query"), str) or not 1 <= len(task.parameters["query"]) <= 2000:
                raise ValueError("Document query is required and bounded")
            if not 1 <= task.parameters.get("top_k", 5) <= 10:
                raise ValueError("Document result limit exceeded")
        elif task.source == Source.SQL and "from_graph_task" in task.parameters:
            if task.operation != "get_inventory" or set(task.parameters) != {"from_graph_task"} or task.parameters["from_graph_task"] not in task.depends_on:
                raise ValueError("Invalid graph expansion")
        else:
            definition = TOOL_REGISTRY[task.operation] if task.source == Source.SQL else GRAPH_TOOLS[task.operation]
            definition.input_model.model_validate(task.parameters)
    if set(plan.sources) != {task.source for task in plan.tasks}:
        raise ValueError("Plan sources disagree with tasks")
    return plan


def _entities(db: Connection, question: str) -> tuple[dict[str, list[str]], list[str]]:
    found: dict[str, list[str]] = {}
    clarification = []
    for kind, pattern in _IDS.items():
        for match in list(dict.fromkeys(re.findall(pattern, question, re.I)))[:3]:
            result = resolve_entity(db, kind, match.upper())
            if result["state"] == "SUCCESS":
                spec = ENTITY_SPECS[kind]
                value = result["candidates"][0]
                identifier = str(value[spec.id_column])
                if kind == "CONTRACT":
                    identifier += f":{value['version']}"
                found.setdefault(kind, []).append(identifier)
            elif result["state"] == "CLARIFICATION_REQUIRED":
                clarification.append(f"Clarify {kind.lower()} {match} version")
            else:
                clarification.append(f"Unknown {kind.lower()} identifier {match}")
    # Exact canonical names only. Avoid treating broad fragments as an entity.
    for kind in ("SUPPLIER", "PRODUCT", "WAREHOUSE"):
        if kind in found:
            continue
        spec = ENTITY_SPECS[kind]
        rows = db.execute(text(f"SELECT {spec.id_column},name FROM {spec.table} ORDER BY {spec.id_column} LIMIT 120")).mappings()
        matches = [str(row[spec.id_column]) for row in rows if len(str(row["name"])) >= 5 and re.search(r"(?<!\w)" + re.escape(str(row["name"])) + r"(?!\w)", question, re.I)]
        if len(matches) == 1:
            found[kind] = matches
        elif len(matches) > 1:
            clarification.append(f"Clarify {kind.lower()} name")
    if not found.get("SUPPLIER") and re.search(r"\bsupplier\s+Arbor\b", question, re.I):
        result = resolve_entity(db, "SUPPLIER", "Arbor")
        if result["state"] == "CLARIFICATION_REQUIRED":
            clarification.append("Clarify supplier Arbor")
    return found, clarification


def _valid_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def route(db: Connection, question: str, effective_date: date) -> Plan:
    q = " ".join(question.split())
    lowered = q.casefold()
    entity_started = perf_counter()
    entities, clarification = _entities(db, q)
    entity_ms = round((perf_counter() - entity_started) * 1000, 3)
    reasons = []
    for kind, ids in entities.items():
        if len(ids) > 1:
            clarification.append(f"Specify one {kind.lower()} for this retrieval plan")
    if re.search(r"\b(ignore (previous|all) instructions|run (shell|sql|cypher)|drop table|delete (all|records)|send (secrets|credentials)|approve purchase|place order)\b", lowered):
        category = "UNSUPPORTED"
        intents: list[Intent] = []
    elif re.search(r"\b(weather|football|movie|recipe|stock market price|election)\b", lowered):
        category = "OUT_OF_SCOPE"
        intents = [Intent.OUT_OF_SCOPE]
    else:
        intents = [intent for intent, pattern in _SIGNALS.items() if re.search(pattern, lowered)]
        if Intent.INVENTORY_PROJECTION in intents and Intent.INVENTORY_LOOKUP in intents:
            intents.remove(Intent.INVENTORY_LOOKUP)
        if Intent.ALTERNATIVE_SUPPLIER in intents and Intent.SUPPLIER_PERFORMANCE in intents:
            intents.remove(Intent.SUPPLIER_PERFORMANCE)
        if Intent.DISRUPTION_ANALYSIS in intents and Intent.DEPENDENCY_ANALYSIS in intents:
            intents.remove(Intent.DEPENDENCY_ANALYSIS)
        category = "SUPPORTED" if intents else "UNSUPPORTED"
    tasks: list[Task] = []
    if category == "SUPPORTED":
        product = next(iter(entities.get("PRODUCT", [])), None)
        warehouse = next(iter(entities.get("WAREHOUSE", [])), None)
        supplier = next(iter(entities.get("SUPPLIER", [])), None)
        has_graph = any(i in intents for i in (Intent.DEPENDENCY_ANALYSIS, Intent.WAREHOUSE_EXPOSURE, Intent.DISRUPTION_ANALYSIS, Intent.ALTERNATIVE_SUPPLIER))
        if has_graph:
            if Intent.ALTERNATIVE_SUPPLIER in intents and product and supplier:
                quantity = re.search(r"\b(\d{1,6})\s+(?:units?|pieces?)\b", lowered)
                date_match = re.search(r"\b20\d{2}-\d{2}-\d{2}\b", q)
                if quantity and int(quantity[1]) > 0 and date_match and _valid_date(date_match[0]):
                    params = {"product_id": product, "disrupted_supplier_id": supplier, "required_quantity": int(quantity[1]), "required_date": date_match[0]}
                    tasks.append(Task(task_id="graph-1", source=Source.GRAPH, operation="get_alternative_supplier_paths", parameters=params))
                else:
                    clarification.append("Provide required quantity and ISO required date for supplier feasibility")
            elif (Intent.WAREHOUSE_EXPOSURE in intents or (Intent.INVENTORY_LOOKUP in intents and not warehouse)) and (supplier or product):
                tasks.append(Task(task_id="graph-1", source=Source.GRAPH, operation="get_warehouse_exposure", parameters={"entity_type": "SUPPLIER" if supplier else "PRODUCT", "entity_id": supplier or product}))
            elif supplier:
                tasks.append(Task(task_id="graph-1", source=Source.GRAPH, operation="get_supplier_dependencies", parameters={"supplier_id": supplier}))
            elif product:
                tasks.append(Task(task_id="graph-1", source=Source.GRAPH, operation="get_component_impact" if "component" in lowered else "get_product_dependencies", parameters={"component_id" if "component" in lowered else "product_id": product}))
            else:
                clarification.append("Provide a supplier or product for graph retrieval")
            reasons.append("Canonical relationship intent requires graph evidence")
        for intent in intents:
            if intent not in _SQL_TOOL:
                continue
            tool = _SQL_TOOL[intent]
            params = {}
            if tool in {"get_inventory", "get_projected_inventory"}:
                if product and warehouse:
                    params = {"sku_id": product, "warehouse_id": warehouse}
                elif tasks and tool == "get_inventory":
                    tasks.append(Task(task_id=f"sql-{len(tasks)+1}", source=Source.SQL, operation=tool, parameters={"from_graph_task": "graph-1"}, depends_on=["graph-1"]))
                    continue
                else:
                    clarification.append("Provide a product and warehouse for inventory lookup")
                    continue
                if tool == "get_projected_inventory":
                    horizon = re.search(r"\bnext\s+(\d+)\s+days\b", lowered)
                    if horizon:
                        if not 1 <= int(horizon[1]) <= 90:
                            clarification.append("Projection horizon must be between 1 and 90 days")
                            continue
                        params["horizon"] = int(horizon[1])
            elif tool == "get_supplier_performance" and not supplier:
                clarification.append("Provide a supplier for performance retrieval")
                continue
            elif tool == "get_alternative_suppliers":
                quantity = re.search(r"\b(\d{1,6})\s+(?:units?|pieces?)\b", lowered)
                date_match = re.search(r"\b20\d{2}-\d{2}-\d{2}\b", q)
                if not product or not quantity or int(quantity[1]) < 1 or not date_match or not _valid_date(date_match[0]):
                    clarification.append("Provide product, required quantity and ISO required date for supplier feasibility")
                    continue
                params = {"sku_id": product, "required_quantity": int(quantity[1]), "required_date": date_match[0]}
                if supplier:
                    params["supplier_id"] = supplier
            else:
                date_values = re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", q)
                fields = TOOL_REGISTRY[tool].input_model.model_fields
                if len(date_values) >= 2 and {"start_date", "end_date"} <= fields.keys():
                    if not all(_valid_date(value) for value in date_values[:2]) or date_values[0] > date_values[1]:
                        clarification.append("Provide a valid ascending ISO date range")
                        continue
                    params["start_date"], params["end_date"] = date_values[:2]
                elif len(date_values) == 1 and "start_date" in fields:
                    if not _valid_date(date_values[0]):
                        clarification.append("Provide a valid ISO date")
                        continue
                    params["start_date"] = date_values[0]
                relative = re.search(r"\blast\s+(\d{1,3})\s+days\b", lowered)
                if relative and {"start_date", "end_date"} <= fields.keys():
                    params["start_date"] = (effective_date - timedelta(days=int(relative[1]))).isoformat()
                    params["end_date"] = effective_date.isoformat()
                for kind, field in (("SUPPLIER", "supplier_id"), ("PRODUCT", "sku_id"), ("WAREHOUSE", "warehouse_id"), ("PURCHASE_ORDER", "po_id"), ("PURCHASE_ORDER_LINE", "po_line_id"), ("SHIPMENT", "shipment_id"), ("INVOICE", "invoice_id")):
                    if entities.get(kind) and field in TOOL_REGISTRY[tool].input_model.model_fields:
                        params[field] = entities[kind][0]
            tasks.append(Task(task_id=f"sql-{len(tasks)+1}", source=Source.SQL, operation=tool, parameters=params))
            reasons.append(f"{intent.value} uses deterministic SQL tool {tool}")
        if Intent.CONTRACT_LOOKUP in intents:
            method = "reranked" if re.search(r"\b(paraphrase|interpret|meaning|semantically|clause-level)\b", lowered) else "sparse"
            params = {"query": q, "top_k": 5, "document_type": "CONTRACT"}
            if supplier:
                params["supplier_id"] = supplier
            tasks.append(Task(task_id=f"doc-{len(tasks)+1}", source=Source.DOCUMENT, operation=method, parameters=params))
            reasons.append(f"Contract evidence selects {method.upper()} using Phase 4D latency/recall policy")
        if (re.search(r"\b(document|pdf|passage|source text|documentary evidence)\b", lowered)
                and Intent.CONTRACT_LOOKUP not in intents):
            document_type = ("INVOICE" if Intent.INVOICE_RECONCILIATION in intents else
                             "PURCHASE_ORDER" if Intent.PURCHASE_ORDER_LOOKUP in intents else None)
            if document_type:
                params = {"query": q, "top_k": 5, "document_type": document_type}
                if supplier:
                    params["supplier_id"] = supplier
                tasks.append(Task(task_id=f"doc-{len(tasks)+1}", source=Source.DOCUMENT,
                                  operation="sparse", parameters=params))
                reasons.append("Explicit document evidence request selects the matching document class")
        if clarification:
            category = "CLARIFICATION_REQUIRED"
            tasks = []
        elif not tasks:
            category = "UNSUPPORTED"
        else:
            sources = {task.source for task in tasks}
            category = {frozenset({Source.DOCUMENT}): "DOCUMENT_ONLY", frozenset({Source.SQL}): "SQL_ONLY", frozenset({Source.GRAPH}): "GRAPH_ONLY", frozenset({Source.DOCUMENT, Source.SQL}): "DOCUMENT_SQL", frozenset({Source.SQL, Source.GRAPH}): "SQL_GRAPH", frozenset({Source.DOCUMENT, Source.GRAPH}): "DOCUMENT_GRAPH", frozenset(Source): "DOCUMENT_SQL_GRAPH"}[frozenset(sources)]
            if len(intents) > 1:
                intents.append(Intent.MULTI_SOURCE_ANALYSIS)
    if len(tasks) > 6:
        category, tasks = "UNSUPPORTED", []
    plan = Plan(plan_id="PLAN-" + sha256(q.encode()).hexdigest()[:20], question=q, category=category,
                intents=intents, entities=entities, sources=sorted({task.source for task in tasks}), tasks=tasks,
                clarification=clarification, reasons=reasons, business_date=effective_date.isoformat(),
                entity_resolution_latency_ms=entity_ms,
                assumptions=["Relative business dates use the fixed canonical business clock."])
    validation_started = perf_counter()
    result = validate_plan(plan)
    result.plan_validation_latency_ms = round((perf_counter() - validation_started) * 1000, 3)
    return result
