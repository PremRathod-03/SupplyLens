"""Conservative parameterized resolution of canonical business identifiers."""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.structured_retrieval.schemas import RetrievalState


@dataclass(frozen=True)
class EntitySpec:
    table: str
    id_column: str
    name_columns: tuple[str, ...] = ()
    extra_columns: tuple[str, ...] = ()
    version_column: str | None = None
    alias_id_columns: tuple[str, ...] = ()


ENTITY_SPECS: dict[str, EntitySpec] = {
    "SUPPLIER": EntitySpec("suppliers", "supplier_id", ("name",), ("status",)),
    "PRODUCT": EntitySpec("products", "sku_id", ("name",), ("category", "unit_of_measure")),
    "WAREHOUSE": EntitySpec("warehouses", "warehouse_id", ("name",), ("location", "status")),
    "PURCHASE_ORDER": EntitySpec("purchase_orders", "po_id", extra_columns=("supplier_id", "status")),
    "PURCHASE_ORDER_LINE": EntitySpec("purchase_order_lines", "po_line_id", extra_columns=("po_id", "sku_id", "warehouse_id")),
    "INVOICE": EntitySpec("invoices", "invoice_id", extra_columns=("supplier_id", "invoice_date", "status"), alias_id_columns=("invoice_number",)),
    "SHIPMENT": EntitySpec("shipments", "shipment_id", extra_columns=("po_line_id", "original_eta", "current_eta", "status")),
    "CONTRACT": EntitySpec("contracts", "contract_id", extra_columns=("supplier_id", "status", "valid_from", "valid_until"), version_column="version"),
}


def _columns(spec: EntitySpec) -> str:
    names = [spec.id_column, *spec.name_columns, *spec.extra_columns]
    if spec.version_column:
        names.append(spec.version_column)
    return ", ".join(dict.fromkeys(names))


def resolve_entity(
    db: Connection, entity_type: str, reference: str, version: int | None = None,
) -> dict:
    """Resolve identifier first, then exact case/edge-whitespace-insensitive name."""
    spec = ENTITY_SPECS.get(entity_type)
    if spec is None:
        return {"state": RetrievalState.EMPTY_RESULT, "candidates": [], "error_classification": "UNSUPPORTED_ENTITY_TYPE"}
    normalized = " ".join(reference.strip().split()).casefold()
    if not normalized:
        return {"state": RetrievalState.EMPTY_RESULT, "candidates": [], "error_classification": "INVALID_REFERENCE"}

    version_clause = f" AND {spec.version_column}=:version" if spec.version_column and version is not None else ""
    params: dict[str, object] = {"reference": normalized, "limit": 11}
    if version_clause:
        params["version"] = version

    id_predicates = [f"lower(trim({spec.id_column}))=:reference"]
    id_predicates.extend(f"lower(trim({column}))=:reference" for column in spec.alias_id_columns)
    selected = _columns(spec)
    exact_query = text(
        f"SELECT {selected} FROM {spec.table} WHERE ({' OR '.join(id_predicates)})"
        f"{version_clause} ORDER BY {spec.id_column}"
        + (f", {spec.version_column}" if spec.version_column else "")
        + " LIMIT :limit"
    )
    matches = [dict(row) for row in db.execute(exact_query, params).mappings().all()]
    match_kind = "EXACT_IDENTIFIER"
    if not matches and spec.name_columns:
        name_predicates = [f"lower(trim({column}))=:reference" for column in spec.name_columns]
        matches = [dict(row) for row in db.execute(text(
            f"SELECT {selected} FROM {spec.table} WHERE ({' OR '.join(name_predicates)})"
            f"{version_clause} ORDER BY {spec.id_column}"
            + (f", {spec.version_column}" if spec.version_column else "")
            + " LIMIT :limit"
        ), params).mappings().all()]
        match_kind = "EXACT_NAME"

    if not matches:
        if any(symbol in normalized for symbol in ("%", "_", "\\")):
            return {"state": RetrievalState.EMPTY_RESULT, "candidates": [], "error_classification": "INVALID_REFERENCE"}
        params["pattern"] = f"%{normalized}%"
        partial_columns = [spec.id_column, *spec.alias_id_columns, *spec.name_columns]
        partial_predicates = [f"lower(trim({column})) LIKE :pattern" for column in partial_columns]
        matches = [dict(row) for row in db.execute(text(
            f"SELECT {selected} FROM {spec.table} WHERE ({' OR '.join(partial_predicates)})"
            f"{version_clause} ORDER BY {spec.id_column}"
            + (f", {spec.version_column}" if spec.version_column else "")
            + " LIMIT :limit"
        ), params).mappings().all()]
        match_kind = "PARTIAL_REFERENCE"

    if not matches:
        return {"state": RetrievalState.EMPTY_RESULT, "candidates": [], "error_classification": "NOT_FOUND"}
    if len(matches) != 1:
        return {
            "state": RetrievalState.CLARIFICATION_REQUIRED,
            "candidates": matches,
            "error_classification": "AMBIGUOUS_ENTITY",
        }
    return {"state": RetrievalState.SUCCESS, "candidates": matches, "match_kind": match_kind}
