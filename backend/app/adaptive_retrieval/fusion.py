"""Deterministic evidence validation, association, conflict and coverage policy."""
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from time import perf_counter
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.adaptive_retrieval.fusion_schemas import (
    CoverageRequirement,
    CoverageState,
    EntityAssociation,
    EvidenceConflict,
    QuarantinedEvidence,
    Readiness,
    UnifiedEvidence,
)
from app.adaptive_retrieval.schemas import (
    EvidenceEnvelope,
    Plan,
    Source,
    State,
    TaskResult,
)
from app.structured_retrieval.entities import ENTITY_SPECS

SOURCE_TABLES = (
    ("suppliers", "supplier_id"), ("products", "sku_id"), ("warehouses", "warehouse_id"),
    ("contracts", "contract_id"), ("purchase_orders", "po_id"),
    ("purchase_order_lines", "po_line_id"), ("shipments", "shipment_id"),
    ("invoices", "invoice_id"), ("invoice_lines", "invoice_line_id"),
    ("goods_receipts", "receipt_id"), ("inventory_ledger", "ledger_id"),
    ("inventory_reservations", "reservation_id"), ("inventory_snapshots", "snapshot_id"),
    ("risk_alerts", "risk_id"), ("demand_records", "demand_id"),
)
CURRENT = {"CURRENT", "FRESH"}
AUTHORITY = {
    Source.SQL: "CANONICAL_OPERATIONAL_FACT",
    Source.DOCUMENT: "DOCUMENT_LANGUAGE_OR_HISTORICAL_CONTENT",
    Source.GRAPH: "DERIVED_RELATIONSHIP_OR_EXPOSURE",
}
MAX_EVIDENCE = 150


def _stable(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))


def _exists(db: Connection, table: str, column: str, identifier: str) -> bool:
    # Every identifier is bound. Table and column names come only from static allowlists.
    return db.execute(text(f"SELECT 1 FROM {table} WHERE {column}=:id LIMIT 1"),
                      {"id": identifier}).first() is not None


def _canonical_entity(db: Connection, kind: str, identifier: str,
                      cache: dict[tuple[str, str], bool]) -> bool:
    key = (kind, identifier)
    if key not in cache:
        spec = ENTITY_SPECS.get(kind)
        if spec is None:
            cache[key] = False
        elif kind == "CONTRACT" and ":" in identifier:
            contract, version = identifier.rsplit(":", 1)
            cache[key] = bool(version.isdigit() and db.execute(text(
                "SELECT 1 FROM contracts WHERE contract_id=:id AND version=:version LIMIT 1"),
                {"id": contract, "version": int(version)}).first())
        else:
            cache[key] = _exists(db, spec.table, spec.id_column, identifier)
    return cache[key]


def _reference(db: Connection, identifier: str, cache: dict[str, bool]) -> bool:
    if identifier not in cache:
        if ":" in identifier and identifier.startswith("CT"):
            contract, version = identifier.rsplit(":", 1)
            cache[identifier] = bool(version.isdigit() and db.execute(text(
                "SELECT 1 FROM contracts WHERE contract_id=:id AND version=:version LIMIT 1"),
                {"id": contract, "version": int(version)}).first())
        elif ":" in identifier and identifier.startswith("S"):
            supplier, product = identifier.split(":", 1)
            cache[identifier] = db.execute(text(
                "SELECT 1 FROM supplier_products WHERE supplier_id=:supplier AND sku_id=:product LIMIT 1"),
                {"supplier": supplier, "product": product}).first() is not None
        else:
            cache[identifier] = any(_exists(db, table, column, identifier) for table, column in SOURCE_TABLES)
    return cache[identifier]


def _document_row(db: Connection, chunk_id: str) -> dict[str, Any] | None:
    row = db.execute(text("""SELECT c.chunk_id,c.document_id,c.run_id,c.text,c.page_start,c.page_end,
      c.clause_id,c.access_scope,c.chunk_type,c.processing_status,
      v.version,v.logical_id,v.dataset_version,v.effective_date,v.expiry_date,d.document_type,
      v.is_current,v.access_scope AS document_scope,p.is_current AS processing_current
      FROM document_chunks c JOIN document_versions v USING(document_id)
      JOIN documents d USING(document_id)
      JOIN document_processing_runs p ON p.run_id=c.run_id
      WHERE c.chunk_id=:id LIMIT 1"""), {"id": chunk_id}).mappings().first()
    return dict(row) if row else None


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def normalize(db: Connection, plan: Plan, raw: list[EvidenceEnvelope],
              task_results: list[TaskResult], deadline_at: float | None = None
              ) -> tuple[list[UnifiedEvidence], list[QuarantinedEvidence], int]:
    """Quarantine malformed/unauthorized records before they can affect coverage."""
    allowed = {task.task_id: (task.source, task.operation) for task in plan.tasks}
    allowed.update({task.task_id: (task.source, task.operation)
                    for task in task_results if task.task_id.startswith("correction-")})
    current_dataset = db.execute(text("SELECT max(dataset_version) FROM dataset_manifests")).scalar_one_or_none()
    entities_cache: dict[tuple[str, str], bool] = {}
    references_cache: dict[str, bool] = {}
    normalized: list[UnifiedEvidence] = []
    rejected: list[QuarantinedEvidence] = []
    for item in raw:
        if deadline_at is not None and perf_counter() >= deadline_at:
            rejected.append(QuarantinedEvidence(
                evidence_id="REDACTED", source=item.source, reason="EVIDENCE_VALIDATION_DEADLINE"))
            continue
        reason: str | None = None
        task = allowed.get(item.task_id)
        if item.access_scope != plan.access_scope or item.access_scope != "LOCAL_DEMO":
            reason = "UNAUTHORIZED_SCOPE"
        elif not item.evidence_id.startswith({Source.SQL: "SQL-", Source.DOCUMENT: "DOC-",
                                               Source.GRAPH: "GRAPH-"}[item.source]):
            reason = "INVALID_EVIDENCE_ID"
        elif task is None or task[0] != item.source:
            reason = "INVALID_TASK_OR_SOURCE"
        elif item.dataset_version and current_dataset and item.dataset_version != current_dataset:
            reason = "DATASET_VERSION_MISMATCH"
        elif any(not _canonical_entity(db, kind, identifier, entities_cache)
                 for kind, ids in item.related_entities.items() for identifier in ids):
            reason = "UNVERIFIED_CANONICAL_ENTITY"
        source_identity = ""
        locator: dict[str, Any] = {}
        document_version: int | None = None
        processing_run: str | None = None
        retrieved_at = datetime.now(timezone.utc)
        relevance: dict[str, Any] = {}
        quality: list[str] = []
        if reason is None and item.source == Source.DOCUMENT:
            chunk = item.content.get("chunk")
            if not isinstance(chunk, dict) or not chunk.get("chunk_id") or not chunk.get("document_id"):
                reason = "MISSING_DOCUMENT_CHUNK"
            elif item.evidence_id != "DOC-" + sha256(str(chunk["chunk_id"]).encode()).hexdigest()[:24]:
                reason = "DOCUMENT_IDENTITY_MISMATCH"
            else:
                row = _document_row(db, str(chunk["chunk_id"]))
                if row is None or row["document_id"] != chunk["document_id"] or row["text"] != chunk.get("text"):
                    reason = "DOCUMENT_SOURCE_MISMATCH"
                elif (row["access_scope"] != "LOCAL_DEMO" or row["document_scope"] != "LOCAL_DEMO"
                      or row["chunk_type"] != "CHILD" or row["processing_status"] != "CHUNKED"
                      or not row["is_current"] or not row["processing_current"]):
                    reason = "INAPPLICABLE_DOCUMENT_VERSION"
                elif (_as_int(chunk.get("document_version")) != row["version"]
                      or _as_int(chunk.get("page_start")) != row["page_start"]
                      or _as_int(chunk.get("page_end")) != row["page_end"]
                      or chunk.get("clause_id") != row["clause_id"]):
                    reason = "DOCUMENT_LOCATOR_MISMATCH"
                elif task is not None and task[0] == Source.DOCUMENT and (
                    (task[1] not in {"sparse", "dense", "rrf", "reranked"}) or
                    (isinstance(chunk.get("document_type"), str) and
                     chunk["document_type"] != row["document_type"])):
                    reason = "DOCUMENT_TYPE_MISMATCH"
                elif row["dataset_version"] and current_dataset and row["dataset_version"] != current_dataset:
                    reason = "DOCUMENT_DATASET_MISMATCH"
                else:
                    for kind, ids in item.related_entities.items():
                        if kind.lower() not in {"supplier", "product", "contract", "warehouse",
                                                "purchase_order", "invoice", "shipment"}:
                            reason = "UNVERIFIED_DOCUMENT_ENTITY_LINK"
                            break
                        for identifier in ids:
                            if not db.execute(text(
                                f"SELECT 1 FROM document_link_{kind.lower()} WHERE document_id=:doc AND entity_id=:id LIMIT 1"),
                                {"doc": chunk["document_id"], "id": identifier.split(":")[0]}).first():
                                reason = "UNVERIFIED_DOCUMENT_ENTITY_LINK"
                                break
                        if reason:
                            break
                if reason is None and row is not None:
                    source_identity = str(chunk["document_id"])
                    document_version = int(row["version"])
                    processing_run = str(row["run_id"])
                    locator = {"document_id": source_identity, "logical_id": row["logical_id"],
                               "chunk_id": chunk["chunk_id"], "page_start": row["page_start"],
                               "page_end": row["page_end"], "clause_id": row["clause_id"]}
                    relevance = {"method": item.content.get("method"), "rank": item.content.get("rank"),
                                 "score": item.content.get("score"), "score_comparable_across_methods": False}
                    if row["effective_date"] and str(row["effective_date"]) > plan.business_date:
                        quality.append("DOCUMENT_NOT_YET_EFFECTIVE")
                    if row["expiry_date"] and str(row["expiry_date"]) < plan.business_date:
                        quality.append("DOCUMENT_EXPIRED_AT_BUSINESS_DATE")
                    # Document-level links never prove that the same ID occurs in this exact passage.
                    quality.append("ENTITY_LINK_IS_DOCUMENT_LEVEL")
        elif reason is None and item.source == Source.SQL:
            data = item.content
            refs = data.get("source_record_ids")
            if not isinstance(refs, list) or not refs:
                reason = "MISSING_SQL_SOURCE_RECORDS"
            elif (item.references != refs or item.related_entities != data.get("related_entity_ids")
                  or item.units != data.get("units") or item.currency != data.get("currency")
                  or item.freshness != data.get("freshness_state")):
                reason = "SQL_ENVELOPE_MISMATCH"
            elif any(not _reference(db, str(ref), references_cache) for ref in refs[:500]):
                reason = "UNVERIFIED_SQL_SOURCE_RECORD"
            elif len(refs) > 500 or data.get("evidence_id") != item.evidence_id:
                reason = "INVALID_SQL_PROVENANCE"
            else:
                source_identity = str(data.get("executed_tool", ""))
                if task is None or source_identity != task[1]:
                    reason = "SQL_TOOL_IDENTITY_MISMATCH"
                else:
                    locator = {"source_record_ids": refs}
                    try:
                        retrieved_at = datetime.fromisoformat(str(data["retrieved_at"]))
                    except (KeyError, ValueError):
                        reason = "INVALID_SQL_RETRIEVAL_TIME"
                    if item.freshness not in CURRENT:
                        quality.append("SQL_DERIVED_SNAPSHOT_STALE_OR_UNPERSISTED")
        elif reason is None and item.source == Source.GRAPH:
            content = item.content
            meta = content.get("graph_evidence")
            nodes = content.get("nodes")
            relationships = content.get("relationships")
            paths = content.get("paths")
            if (not isinstance(meta, dict) or not isinstance(nodes, list)
                or not isinstance(relationships, list) or not isinstance(paths, list)
                or not all(isinstance(node, dict) for node in nodes)
                or not all(isinstance(rel, dict) for rel in relationships)
                or not all(isinstance(path, dict) for path in paths)):
                reason = "MALFORMED_GRAPH_EVIDENCE"
            elif meta.get("evidence_id") != item.evidence_id or meta.get("access_scope") != "LOCAL_DEMO":
                reason = "GRAPH_PROVENANCE_MISMATCH"
            elif (item.references != meta.get("source_record_references")
                  or item.projection_version != meta.get("projection_version")
                  or item.dataset_version != meta.get("dataset_version")):
                reason = "GRAPH_ENVELOPE_MISMATCH"
            else:
                node_ids = {str(n.get("node_id")) for n in nodes}
                rel_ids = {str(r.get("relationship_id")) for r in relationships}
                if set(meta.get("node_identifiers", [])) != node_ids or set(meta.get("relationship_identifiers", [])) != rel_ids:
                    reason = "GRAPH_IDENTITY_MISMATCH"
                elif any(r.get("start_node_id") not in node_ids or r.get("end_node_id") not in node_ids
                       for r in relationships) or any(
                           set(p.get("node_ids", [])) - node_ids or set(p.get("relationship_ids", [])) - rel_ids
                           for p in paths):
                    reason = "INVALID_GRAPH_PATH"
                elif item.freshness != "CURRENT":
                    reason = "STALE_GRAPH_EVIDENCE"
                else:
                    source_identity = str(meta.get("tool_identity", ""))
                    if task is None or source_identity != task[1]:
                        reason = "GRAPH_TOOL_IDENTITY_MISMATCH"
                    else:
                        locator = {"relationship_ids": sorted(rel_ids),
                                   "paths": [p.get("relationship_ids", []) for p in paths],
                                   "source_record_ids": meta.get("source_record_references", [])}
        if reason:
            rejected.append(QuarantinedEvidence(
                evidence_id="REDACTED" if reason == "UNAUTHORIZED_SCOPE" else item.evidence_id,
                source=item.source, reason=reason))
            continue
        if len(normalized) >= MAX_EVIDENCE:
            rejected.append(QuarantinedEvidence(evidence_id=item.evidence_id, source=item.source, reason="EVIDENCE_PACKET_LIMIT"))
            continue
        normalized.append(UnifiedEvidence(
            evidence_id=item.evidence_id, source=item.source, source_identity=source_identity,
            task_ids=[item.task_id], canonical_entities=item.related_entities, content=item.content,
            units=item.units, currency=item.currency, citation_locator=locator,
            document_version=document_version, processing_run_id=processing_run,
            business_date=item.business_date, dataset_version=item.dataset_version,
            operational_version=item.operational_version, projection_version=item.projection_version,
            retrieved_at=retrieved_at, freshness=item.freshness or "UNKNOWN",
            access_scope=item.access_scope, relevance=relevance, authority=AUTHORITY[item.source],
            limitations=item.limitations,
            quality_reasons=["PROVENANCE_VERIFIED", "CANONICAL_ENTITIES_VERIFIED",
                             f"AUTHORITY_{AUTHORITY[item.source]}", *quality],
            original_evidence_ids=[item.evidence_id]))
    return normalized, rejected, len(raw)


def deduplicate(evidence: list[UnifiedEvidence]) -> list[UnifiedEvidence]:
    """Merge only identical source identities, versions, records and values."""
    seen: dict[str, UnifiedEvidence] = {}
    for row in evidence:
        if row.source == Source.DOCUMENT:
            key = _stable(["DOC", row.source_identity, row.document_version,
                           row.processing_run_id, row.citation_locator.get("chunk_id")])
        elif row.source == Source.SQL:
            key = _stable(["SQL", row.source_identity, row.citation_locator.get("source_record_ids"),
                           row.content.get("structured_values"), row.business_date,
                           row.units, row.currency])
        else:
            key = _stable(["GRAPH", row.source_identity, row.citation_locator.get("paths"),
                           row.citation_locator.get("relationship_ids"), row.projection_version])
        if key in seen:
            present = seen[key]
            present.task_ids = sorted(set(present.task_ids + row.task_ids))
            present.original_evidence_ids = sorted(set(present.original_evidence_ids + row.original_evidence_ids))
        else:
            seen[key] = row
    return list(seen.values())


def associate(db: Connection, evidence: list[UnifiedEvidence]) -> list[EntityAssociation]:
    """Only emit exact shared identities or relationships read from canonical tables."""
    by_entity: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in evidence:
        for kind, ids in row.canonical_entities.items():
            for identifier in ids:
                by_entity[(kind, identifier)].add(row.evidence_id)
    links: list[EntityAssociation] = []
    for (kind, identifier), evidence_ids in sorted(by_entity.items()):
        if len(evidence_ids) > 1:
            links.append(EntityAssociation(left_type=kind, left_id=identifier,
                right_type=kind, right_id=identifier, relationship="SAME_CANONICAL_ENTITY",
                evidence_ids=sorted(evidence_ids)))
    line_ids = [identifier for kind, identifier in by_entity if kind == "PURCHASE_ORDER_LINE"]
    if line_ids:
        rows = db.execute(text("""SELECT l.po_line_id,l.po_id,l.sku_id,l.warehouse_id,
          p.supplier_id FROM purchase_order_lines l JOIN purchase_orders p USING(po_id)
          WHERE l.po_line_id=ANY(:ids)"""), {"ids": line_ids}).mappings()
        for record in rows:
            left = ("PURCHASE_ORDER_LINE", str(record["po_line_id"]))
            for kind, column, relation in (
                ("PURCHASE_ORDER", "po_id", "BELONGS_TO_ORDER"),
                ("PRODUCT", "sku_id", "ORDERS_PRODUCT"),
                ("WAREHOUSE", "warehouse_id", "DELIVERS_TO_WAREHOUSE"),
                ("SUPPLIER", "supplier_id", "ORDERED_FROM_SUPPLIER"),
            ):
                right = (kind, str(record[column]))
                if left in by_entity and right in by_entity:
                    links.append(EntityAssociation(left_type=left[0], left_id=left[1],
                        right_type=right[0], right_id=right[1], relationship=relation,
                        evidence_ids=sorted(by_entity[left] | by_entity[right])))
    invoice_ids = [identifier for kind, identifier in by_entity if kind == "INVOICE"]
    if invoice_ids:
        rows = db.execute(text("""SELECT il.invoice_id,il.po_line_id,l.po_id,l.sku_id
          FROM invoice_lines il JOIN purchase_order_lines l USING(po_line_id)
          WHERE il.invoice_id=ANY(:ids)"""), {"ids": invoice_ids}).mappings()
        for record in rows:
            left = ("INVOICE", str(record["invoice_id"]))
            for kind, column, relation in (
                ("PURCHASE_ORDER_LINE", "po_line_id", "INVOICES_LINE"),
                ("PURCHASE_ORDER", "po_id", "INVOICES_ORDER"),
                ("PRODUCT", "sku_id", "INVOICES_PRODUCT"),
            ):
                right = (kind, str(record[column]))
                if right in by_entity:
                    links.append(EntityAssociation(left_type=left[0], left_id=left[1],
                        right_type=right[0], right_id=right[1], relationship=relation,
                        evidence_ids=sorted(by_entity[left] | by_entity[right])))
    return links[:200]


def conflicts(db: Connection, evidence: list[UnifiedEvidence]) -> list[EvidenceConflict]:
    found: list[EvidenceConflict] = []
    comparable: dict[tuple[str, str, str, str, str], tuple[str, str]] = {}
    semantic: dict[tuple[str, str, str, str], tuple[str, str | None, str, str]] = {}
    documents: dict[str, tuple[int | None, str]] = {}
    for row in evidence:
        if row.source == Source.SQL:
            values = row.content.get("structured_values", {})
            if not isinstance(values, dict):
                continue
            if values.get("snapshot_on_hand_delta") not in (None, 0, "0") or values.get("snapshot_reserved_delta") not in (None, 0, "0"):
                found.append(EvidenceConflict(classification="STALE_DERIVED_SNAPSHOT",
                    fact_type="INVENTORY_SNAPSHOT", evidence_ids=[row.evidence_id],
                    reason="Persisted snapshot differs from the canonical ledger/reservations; ledger values remain authoritative."))
            for field in ("ledger_on_hand", "available", "ordered_qty", "unit_price", "status", "shipped_qty"):
                if field not in values or values[field] is None:
                    continue
                identity = _stable(row.canonical_entities)
                key = (row.source_identity, identity, field, row.business_date or "", row.units.get(field, row.currency or ""))
                value = str(values[field])
                if field != "status":
                    try:
                        value = str(Decimal(value))
                    except InvalidOperation:
                        continue
                earlier = comparable.get(key)
                if earlier and earlier[0] != value:
                    found.append(EvidenceConflict(classification="GENUINE_CONTRADICTION",
                        fact_type=field, evidence_ids=[earlier[1], row.evidence_id],
                        reason="Canonical records report different values for the same fact, entity, unit and business date."))
                else:
                    comparable[key] = (value, row.evidence_id)
                same_fact = (row.source_identity, identity, field, row.business_date or "")
                other = semantic.get(same_fact)
                if other and (other[0], other[1]) != (row.units.get(field, ""), row.currency):
                    found.append(EvidenceConflict(classification="INCOMPARABLE_UNIT_OR_CURRENCY",
                        fact_type=field, evidence_ids=[other[3], row.evidence_id],
                        reason="The apparent values have different units or currencies; no numerical contradiction is inferred."))
                semantic[same_fact] = (row.units.get(field, ""), row.currency, value, row.evidence_id)
        elif row.source == Source.DOCUMENT and any(reason.startswith("DOCUMENT_") for reason in row.quality_reasons
                                                     if reason != "ENTITY_LINK_IS_DOCUMENT_LEVEL"):
            found.append(EvidenceConflict(classification="DOCUMENT_DATE_MISMATCH",
                fact_type="DOCUMENT_APPLICABILITY", evidence_ids=[row.evidence_id],
                reason="Document effective or expiry date does not cover the requested business date."))
        elif row.source == Source.DOCUMENT:
            logical = str(row.citation_locator.get("logical_id", ""))
            previous = documents.get(logical)
            if previous and previous[0] != row.document_version:
                found.append(EvidenceConflict(classification="HISTORICAL_VERSION_DIFFERENCE",
                    fact_type="DOCUMENT_VERSION", evidence_ids=[previous[1], row.evidence_id],
                    reason="Different versions of one logical document are a historical change, not automatically a contradiction."))
            documents[logical] = (row.document_version, row.evidence_id)
        elif row.source == Source.GRAPH:
            for relationship in row.content.get("relationships", []):
                kind = relationship.get("relationship_type")
                start = relationship.get("start_node_id")
                end = relationship.get("end_node_id")
                query = {
                    "SUPPLIES": ("supplier_products", "supplier_id", "sku_id"),
                    "STOCKED_AT": ("inventory_policies", "sku_id", "warehouse_id"),
                    "COMPONENT_OF": ("bill_of_materials", "component_sku", "parent_sku"),
                }.get(kind)
                if query and not db.execute(text(
                    f"SELECT 1 FROM {query[0]} WHERE {query[1]}=:start AND {query[2]}=:end LIMIT 1"),
                    {"start": start, "end": end}).first():
                    found.append(EvidenceConflict(classification="GRAPH_CANONICAL_MISMATCH",
                        fact_type=str(kind), evidence_ids=[row.evidence_id],
                        reason="Derived relationship is absent from the current canonical relation table."))
    return found


def _doc_phrase(question: str, row: UnifiedEvidence) -> bool:
    chunk = row.content.get("chunk", {})
    source = str(chunk.get("text", "")).casefold()
    section = str(chunk.get("section_title", "")).casefold()
    request = question.casefold()
    if "credit" in request:
        return "credit" in source and bool(re.search(r"deliver(?:y|ies)", source)) if "deliver" in request else "credit" in source
    if "notif" in request:
        return bool(re.search(r"notif|notify", source))
    if "payment" in request:
        return "payment" in source
    if "penalt" in request:
        return "penalt" in source
    if "remed" in request:
        return "remed" in section and bool(re.search(r"credit|penalt|termination|refund", source))
    if "obligation" in request:
        return "obligation" in section and bool(source.strip())
    return False


def _sql_complete(operation: str, row: UnifiedEvidence) -> bool:
    values = row.content.get("structured_values", {})
    if not isinstance(values, dict):
        return False
    required = {
        "get_inventory": ("sku_id", "warehouse_id", "ledger_on_hand", "reserved", "available"),
        "get_open_purchase_orders": ("po_id", "po_line_id", "sku_id", "ordered_qty", "unit_price"),
        "get_invoice_discrepancies": ("invoice_id", "lines", "classification"),
        "get_alternative_suppliers": ("sku_id", "supplier_id", "supplier_status",
            "lead_time_days", "available_capacity", "minimum_order_quantity",
            "contract_validity", "product_eligibility", "feasible"),
    }.get(operation, ())
    if any(values.get(field) is None for field in required):
        return False
    if operation == "get_alternative_suppliers":
        return bool(values.get("feasible") and values.get("product_eligibility") and values.get("contract_validity"))
    if operation == "get_invoice_discrepancies":
        return bool(values.get("lines"))
    return True


def coverage(plan: Plan, evidence: list[UnifiedEvidence],
             task_results: list[TaskResult], issues: list[EvidenceConflict],
             quarantined: list[QuarantinedEvidence],
             correction_for: dict[str, str] | None = None) -> list[CoverageRequirement]:
    by_id = {task.task_id: task for task in task_results}
    output: list[CoverageRequirement] = []
    affected = {eid for issue in issues if issue.classification in
                {"GENUINE_CONTRADICTION", "GRAPH_CANONICAL_MISMATCH", "DOCUMENT_DATE_MISMATCH"}
                for eid in issue.evidence_ids}
    for task in plan.tasks:
        rows = [row for row in evidence if row.source == task.source and
                (task.task_id in row.task_ids or any(correction_for.get(task_id) == task.task_id
                 for task_id in row.task_ids) if correction_for else task.task_id in row.task_ids)]
        matching: list[UnifiedEvidence] = []
        for row in rows:
            if task.source == Source.SQL:
                required = {"sku_id": "PRODUCT", "warehouse_id": "WAREHOUSE", "supplier_id": "SUPPLIER",
                            "po_id": "PURCHASE_ORDER", "invoice_id": "INVOICE"}
                if all(str(task.parameters[field]) in row.canonical_entities.get(kind, [])
                       for field, kind in required.items() if field in task.parameters):
                    matching.append(row)
            elif task.source == Source.DOCUMENT:
                if not task.parameters.get("supplier_id") or task.parameters["supplier_id"] in row.canonical_entities.get("SUPPLIER", []):
                    matching.append(row)
            else:
                matching.append(row)
        ids = [row.evidence_id for row in matching]
        outcome = by_id.get(task.task_id)
        reason: list[str] = []
        if outcome and outcome.state in {State.UNAVAILABLE, State.TIMEOUT, State.ERROR}:
            state = CoverageState.UNAVAILABLE
            reason.append(f"TASK_{outcome.state}")
        elif outcome and outcome.state == State.STALE_SOURCE:
            state = CoverageState.STALE
            reason.append("SOURCE_STALE")
        elif any(eid in affected for eid in ids):
            state = CoverageState.CONFLICTING
            reason.append("UNRESOLVED_SOURCE_CONFLICT")
        elif ids and task.source == Source.DOCUMENT:
            supporting = [row for row in matching if _doc_phrase(plan.question, row) and not
                          any(q.startswith("DOCUMENT_") for q in row.quality_reasons
                              if q != "ENTITY_LINK_IS_DOCUMENT_LEVEL")]
            if supporting:
                ids = [row.evidence_id for row in supporting]
                state = CoverageState.SATISFIED
                reason.append("EXACT_REQUESTED_PHRASE_IN_SOURCE_PASSAGE")
            else:
                state = CoverageState.PARTIALLY_SATISFIED
                reason.append("DOCUMENT_CANDIDATE_WITHOUT_DETERMINISTIC_CLAUSE_SUPPORT")
        elif ids and task.source == Source.GRAPH and not any(row.content.get("relationships") or row.content.get("paths") for row in matching):
            state = CoverageState.PARTIALLY_SATISFIED
            reason.append("GRAPH_NODES_WITHOUT_REQUIRED_RELATIONSHIP")
        elif ids and task.source == Source.SQL and not any(_sql_complete(task.operation, row) for row in matching):
            state = CoverageState.PARTIALLY_SATISFIED
            reason.append("REQUIRED_CANONICAL_FIELDS_OR_FEASIBILITY_MISSING")
        elif ids:
            state = CoverageState.SATISFIED
            reason.append("VALID_SOURCE_AND_ENTITY_ALIGNMENT")
            if any(row.freshness not in CURRENT for row in matching):
                reason.append("DERIVED_SNAPSHOT_STALE_CANONICAL_VALUES_PRESERVED")
        else:
            state = CoverageState.INVALID if any(item.evidence_id in [raw.evidence_id for raw in
                 (outcome.evidence if outcome else [])] for item in quarantined) else CoverageState.MISSING
            reason.append("NO_VALID_MATCHING_EVIDENCE")
        output.append(CoverageRequirement(requirement_id=task.task_id, fact_type=task.operation,
            entity_filters={k: v for k, v in plan.entities.items()}, state=state,
            evidence_ids=ids, reasons=reason))
    return output


def readiness(plan: Plan, requirements: list[CoverageRequirement],
              evidence: list[UnifiedEvidence]) -> Readiness:
    if plan.category in {"CLARIFICATION_REQUIRED", "OUT_OF_SCOPE", "UNSUPPORTED"}:
        return Readiness(plan.category)
    if not requirements:
        return Readiness.UNANSWERABLE
    if all(row.state == CoverageState.SATISFIED for row in requirements):
        return Readiness.READY
    if evidence:
        return Readiness.PARTIAL
    return Readiness.UNANSWERABLE


def assemble_context(evidence: list[UnifiedEvidence], requirements: list[CoverageRequirement],
                     budget: int) -> tuple[list[dict[str, Any]], int, int]:
    """Estimate tokens conservatively and omit whole records, never partial clauses/values."""
    required_ids = {eid for row in requirements for eid in row.evidence_ids}
    ordered = sorted(evidence, key=lambda row: (row.evidence_id not in required_ids,
                  {Source.SQL: 0, Source.DOCUMENT: 1, Source.GRAPH: 2}[row.source], row.evidence_id))
    packet: list[dict[str, Any]] = []
    tokens = 0
    omitted = 0
    for row in ordered:
        content = row.content
        locator = row.citation_locator
        content_kind = "EXACT_SOURCE_CONTENT"
        if row.source == Source.GRAPH:
            # The full graph result remains in evidence. Context carries exact ordered
            # path and relationship locators without repeating large node properties.
            paths = row.content.get("paths", [])
            path_rel_ids = {rid for path in paths for rid in path.get("relationship_ids", [])}
            content = {
                "paths": paths,
                "relationships": [
                    {"relationship_id": rel.get("relationship_id"),
                     "relationship_type": rel.get("relationship_type"),
                     "start_node_id": rel.get("start_node_id"),
                     "end_node_id": rel.get("end_node_id"),
                     "source_record_id": rel.get("properties", {}).get("source_record_id")}
                    for rel in row.content.get("relationships", [])
                    if not path_rel_ids or rel.get("relationship_id") in path_rel_ids
                ],
            }
            locator = {"projection_version": row.projection_version,
                       "full_evidence_id": row.evidence_id}
            content_kind = "EXACT_GRAPH_PATH_AND_RELATIONSHIP_LOCATORS"
        entry = {"citation_id": row.evidence_id, "source": row.source,
                 "locator": locator, "content": content, "content_kind": content_kind,
                 "entities": row.canonical_entities, "limitations": row.limitations}
        estimate = max(1, (len(_stable(entry)) + 3) // 4)
        if tokens + estimate > budget:
            omitted += 1
            continue
        packet.append(entry)
        tokens += estimate
    return packet, tokens, omitted
