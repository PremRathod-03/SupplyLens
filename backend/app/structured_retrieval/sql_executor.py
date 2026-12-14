"""Read-only execution boundary for internally proposed analytical SQL."""

import json
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from time import perf_counter
from typing import Any

from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.structured_retrieval.role_verification import verify_analytical_role
from app.structured_retrieval.schemas import RetrievalState, SQLProposal
from app.structured_retrieval.sql_policy import (
    MAX_ROWS,
    VIEW_UNITS,
    SQLRejected,
    ValidatedQuery,
    validate_analytical_sql,
)

MAX_RESPONSE_BYTES = 1_000_000
MAX_CELL_TEXT = 8_192


def validate_proposal(proposal: SQLProposal) -> ValidatedQuery:
    if proposal.business_date is not None:
        raise SQLRejected("BUSINESS_DATE_NOT_ENFORCED")
    validated = validate_analytical_sql(proposal.proposed_sql, proposal.parameters)
    if set(validated.views) != set(proposal.intended_views):
        raise SQLRejected("DECLARED_VIEW_MISMATCH")
    return validated


def _json_value(value: Any, depth: int = 0) -> Any:
    if depth > 8:
        return "[maximum nesting depth exceeded]"
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key)[:256]: _json_value(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item, depth + 1) for item in value[:500]]
    if isinstance(value, str) and len(value) > MAX_CELL_TEXT:
        return value[:MAX_CELL_TEXT] + "…[cell truncated]"
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)[:MAX_CELL_TEXT]


def _state_error(state: RetrievalState, trace_id: str, query_id: str, started: float, code: str) -> dict:
    return {"state": state, "trace_id": trace_id, "query_id": query_id,
        "columns": [], "rows": [], "truncated": False, "evidence": [],
        "error_classification": code, "latency_ms": round((perf_counter()-started)*1000, 3)}


def execute_analytical_query(
    engine: Engine | None,
    proposal: SQLProposal,
    *,
    trace_id: str,
) -> dict:
    """Validate, then run one SELECT through a distinct read-only role."""
    started = perf_counter()
    try:
        validated = validate_proposal(proposal)
    except SQLRejected as exc:
        return _state_error(RetrievalState.REJECTED_QUERY, trace_id, "rejected", started, exc.classification)
    if engine is None:
        return _state_error(RetrievalState.EXECUTION_FAILED, trace_id, validated.query_id, started, "ANALYTICS_ROLE_NOT_CONFIGURED")

    try:
        role_audit = verify_analytical_role(engine)
    except Exception:
        return _state_error(RetrievalState.EXECUTION_FAILED, trace_id, validated.query_id, started, "ANALYTICS_ROLE_AUDIT_FAILED")
    if not role_audit.get("passed"):
        return _state_error(RetrievalState.EXECUTION_FAILED, trace_id, validated.query_id, started, "ANALYTICS_ROLE_POLICY_FAILED")

    try:
        with engine.connect() as connection:
            with connection.begin():
                # Must be the first transaction statement; all SQL text below is
                # parameterized and this transaction is independently read-only.
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                connection.exec_driver_sql("SET LOCAL statement_timeout = '3000ms'")
                result = connection.exec_driver_sql(validated.execution_sql, validated.parameters)
                columns = list(result.keys())
                fetched = result.mappings().fetchmany(MAX_ROWS + 1)
                truncated = len(fetched) > MAX_ROWS
                rows = [{key: _json_value(value) for key, value in row.items()} for row in fetched[:MAX_ROWS]]
                encoded = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
                if len(encoded) > MAX_RESPONSE_BYTES:
                    return _state_error(RetrievalState.EXECUTION_FAILED, trace_id, validated.query_id, started, "RESPONSE_SIZE_LIMIT")

                evidence: list[dict[str, Any]] = []
                for row in rows:
                    row_fingerprint = sha256(json.dumps(row, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()[:12]
                    record_ids = sorted({
                        str(value) for key, value in row.items()
                        if value is not None and (key.endswith("_id") or key.endswith("_line_id"))
                    })
                    entity_names = {
                        "supplier_id": "SUPPLIER", "sku_id": "PRODUCT", "warehouse_id": "WAREHOUSE",
                        "purchase_order_id": "PURCHASE_ORDER", "purchase_order_line_id": "PURCHASE_ORDER_LINE",
                        "invoice_id": "INVOICE", "shipment_id": "SHIPMENT", "contract_id": "CONTRACT",
                    }
                    related_entities = {
                        entity_names[key]: [str(value)] for key, value in row.items()
                        if key in entity_names and value is not None
                    }
                    units = {}
                    for column in columns:
                        candidates = {VIEW_UNITS[view][column] for view in validated.views if column in VIEW_UNITS.get(view, {})}
                        if len(candidates) == 1:
                            units[column] = next(iter(candidates))
                    evidence.append({
                        "evidence_id": "SQL-" + validated.query_id + "-" + str(len(evidence)+1) + "-" + row_fingerprint,
                        "source_type": "SQL",
                        "executed_tool": "approved_query:" + validated.query_id,
                        "source_record_ids": record_ids,
                        "related_entity_ids": related_entities,
                        "structured_values": row,
                        "units": units, "currency": row.get("currency", "INR" if any(unit.startswith("INR") for unit in units.values()) else None),
                        "effective_business_date": row.get("effective_business_date"),
                        "retrieved_at": datetime.now(timezone.utc).isoformat(),
                        "dataset_version": None,
                        "operational_snapshot_version": row.get("current_operational_version"),
                        "access_scope": "LOCAL_DEMO", "freshness_state": row.get("freshness_state", "UNKNOWN"),
                        "assumptions": ["SQL was authored independently and passed the restricted analytical AST policy."],
                        "limitations": [
                            "No LLM generated or selected this query.",
                            "An effective business date is asserted only when the approved view returned that field.",
                            "Dataset version is unavailable in the selected analytical projection.",
                        ],
                    })
                return {"state": RetrievalState.SUCCESS if rows else RetrievalState.EMPTY_RESULT,
                    "trace_id": trace_id, "query_id": validated.query_id, "columns": columns,
                    "rows": rows, "truncated": truncated, "evidence": evidence,
                    "error_classification": None, "latency_ms": round((perf_counter()-started)*1000, 3)}
    except (SQLAlchemyError, DBAPIError) as exc:
        original = getattr(exc, "orig", None)
        sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
        if sqlstate == "57014" or "statement timeout" in str(original).lower():
            return _state_error(RetrievalState.TIMEOUT, trace_id, validated.query_id, started, "STATEMENT_TIMEOUT")
        return _state_error(RetrievalState.EXECUTION_FAILED, trace_id, validated.query_id, started, "DATABASE_EXECUTION_ERROR")
