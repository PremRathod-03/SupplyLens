"""Narrow PostgreSQL AST policy for internally proposed analytical SQL.

AST validation is defense in depth. Execution still requires the separate
read-only analyst role and a read-only PostgreSQL transaction.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import NoReturn

import sqlglot
from sqlalchemy import text as sqlalchemy_text
from sqlglot import exp
from sqlglot.errors import ParseError

MAX_SQL_LENGTH = 20_000
MAX_ROWS = 200
MAX_JOINS = 4


class SQLRejected(ValueError):
    def __init__(self, classification: str):
        super().__init__(classification)
        self.classification = classification


@dataclass(frozen=True)
class ValidatedQuery:
    sql: str
    parameters: dict
    views: tuple[str, ...]
    limit: int | None
    query_id: str
    execution_sql: str


VIEW_COLUMNS: dict[str, frozenset[str]] = {
    "v_inventory_position": frozenset({
        "sku_id", "product_name", "category", "warehouse_id", "warehouse_name",
        "ledger_on_hand", "reserved_quantity", "available_quantity", "safety_stock",
        "reorder_point", "snapshot_on_hand", "snapshot_reserved", "snapshot_as_of",
        "snapshot_on_hand_delta", "snapshot_reserved_delta", "effective_business_date",
    }),
    "v_supplier_performance": frozenset({
        "supplier_id", "supplier_name", "supplier_status", "purchase_order_id",
        "purchase_order_line_id", "order_date", "due_date", "ordered_quantity",
        "received_quantity", "completion_date", "lead_time_days", "on_time",
    }),
    "v_purchase_order_lines": frozenset({
        "purchase_order_id", "supplier_id", "supplier_name", "order_date", "order_status",
        "purchase_order_line_id", "sku_id", "product_name", "category", "warehouse_id",
        "ordered_quantity", "unit_price", "currency", "due_date", "line_status",
        "received_quantity", "outstanding_quantity", "ordered_line_value",
    }),
    "v_shipment_status": frozenset({
        "shipment_id", "purchase_order_id", "purchase_order_line_id", "supplier_id",
        "sku_id", "warehouse_id", "shipped_quantity", "received_quantity",
        "outstanding_quantity", "dispatch_date", "original_eta", "current_eta", "status",
    }),
    "v_procurement_expenditure": frozenset({
        "purchase_order_id", "supplier_id", "supplier_name", "order_date", "order_status",
        "purchase_order_line_id", "sku_id", "product_name", "category", "warehouse_id",
        "ordered_quantity", "unit_price", "currency", "ordered_value",
    }),
    "v_invoice_matching": frozenset({
        "invoice_id", "invoice_number", "invoice_date", "invoice_status", "supplier_id",
        "invoice_line_id", "purchase_order_id", "purchase_order_line_id", "sku_id",
        "warehouse_id", "ordered_quantity", "received_quantity", "invoiced_quantity",
        "order_unit_price", "invoice_unit_price", "price_delta", "quantity_delta",
        "matching_reason",
    }),
    "v_approved_supplier_products": frozenset({
        "supplier_id", "supplier_name", "supplier_status", "sku_id", "product_name",
        "approved", "unit_cost", "currency", "lead_time_days", "minimum_order_quantity",
        "available_capacity", "capacity_period", "relationship_valid_from", "relationship_valid_until",
        "contract_id", "contract_version", "contract_status", "contract_valid_from", "contract_valid_until",
    }),
    "v_risk_projection_details": frozenset({
        "risk_id", "supplier_id", "sku_id", "warehouse_id", "score", "severity",
        "conditions", "operational_version", "risk_status", "effective_business_date",
        "first_shortage_date", "last_evaluated_at", "current_operational_version", "freshness_state",
    }),
}

VIEW_UNITS: dict[str, dict[str, str]] = {
    "v_inventory_position": {"ledger_on_hand": "units", "reserved_quantity": "units", "available_quantity": "units", "safety_stock": "units", "reorder_point": "units"},
    "v_supplier_performance": {"ordered_quantity": "units", "received_quantity": "units", "lead_time_days": "days"},
    "v_purchase_order_lines": {"ordered_quantity": "units", "received_quantity": "units", "outstanding_quantity": "units", "unit_price": "INR per unit", "ordered_line_value": "INR"},
    "v_shipment_status": {"shipped_quantity": "units", "received_quantity": "units", "outstanding_quantity": "units"},
    "v_procurement_expenditure": {"ordered_quantity": "units", "unit_price": "INR per unit", "ordered_value": "INR"},
    "v_invoice_matching": {"ordered_quantity": "units", "received_quantity": "units", "invoiced_quantity": "units", "quantity_delta": "units", "order_unit_price": "INR per unit", "invoice_unit_price": "INR per unit", "price_delta": "INR per unit"},
    "v_approved_supplier_products": {"lead_time_days": "days", "unit_cost": "INR per unit", "minimum_order_quantity": "units", "available_capacity": "units per capacity_period"},
    "v_risk_projection_details": {"score": "severity points, not probability"},
}

SAFE_FUNCTIONS = frozenset({
    "COUNT", "SUM", "AVG", "MIN", "MAX", "COALESCE", "NULLIF", "LOWER",
    "UPPER", "TRIM", "BTRIM", "ROUND", "ABS", "DATE_TRUNC", "EXTRACT",
})

_ALLOWED_NODE_TYPES = (
    exp.Select, exp.From, exp.Table, exp.TableAlias, exp.Identifier, exp.Column, exp.Alias, exp.Literal,
    exp.Placeholder, exp.Paren, exp.And, exp.Or, exp.Not, exp.EQ, exp.NEQ, exp.GT,
    exp.GTE, exp.LT, exp.LTE, exp.Is, exp.In, exp.Between, exp.Like, exp.ILike,
    exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.Neg, exp.Boolean, exp.Null,
    exp.Cast, exp.DataType, exp.Anonymous, exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max,
    exp.Coalesce, exp.Nullif, exp.Lower, exp.Upper, exp.Trim, exp.Round,
    exp.DateTrunc, exp.Extract, exp.Order, exp.Ordered, exp.Group, exp.Limit,
    exp.Offset, exp.Join, exp.Where, exp.Having, exp.Distinct, exp.Star,
)

_OPERATOR_NODE_TYPES = (
    exp.And, exp.Or, exp.Not, exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE,
    exp.Is, exp.In, exp.Between, exp.Like, exp.ILike, exp.Add, exp.Sub, exp.Mul,
    exp.Div, exp.Mod, exp.Neg,
)


def _reject(code: str) -> NoReturn:
    raise SQLRejected(code)


def validate_analytical_sql(sql: str, parameters: dict | None = None) -> ValidatedQuery:
    if not isinstance(sql, str) or not sql.strip() or len(sql.encode("utf-8")) > MAX_SQL_LENGTH:
        _reject("INVALID_SQL_LENGTH")
    try:
        parsed = sqlglot.parse(sql, read="postgres")
    except (ParseError, ValueError):
        _reject("SQL_PARSE_ERROR")
    if len(parsed) != 1 or parsed[0] is None:
        _reject("MULTIPLE_STATEMENTS")
    root = parsed[0]
    if root is None:
        _reject("SQL_PARSE_ERROR")
    if root.find(exp.Union):
        _reject("NESTED_QUERY_UNSUPPORTED")
    if not isinstance(root, exp.Select):
        _reject("SELECT_ONLY")

    # Until relation binding for nested scopes is explicitly implemented,
    # reject subqueries and CTEs rather than validating only the root query.
    if root.find(exp.With) or root.find(exp.Subquery):
        _reject("NESTED_QUERY_UNSUPPORTED")
    if root.find(exp.Into) or root.find(exp.Lock) or root.find(exp.Command):
        _reject("UNSAFE_QUERY_CONSTRUCT")

    joins = list(root.find_all(exp.Join))
    if len(joins) > MAX_JOINS:
        _reject("JOIN_LIMIT_EXCEEDED")
    for join in joins:
        if not join.args.get("on") or join.args.get("using"):
            _reject("JOIN_REQUIRES_ON")
        if join.args.get("side") not in (None, "LEFT", "INNER") or join.args.get("kind"):
            _reject("JOIN_TYPE_UNSUPPORTED")

    relations: dict[str, tuple[str, frozenset[str]]] = {}
    for table in root.find_all(exp.Table):
        table_name = table.name.lower()
        schema = table.db.lower()
        if table.catalog or schema not in ("", "analytics") or table_name not in VIEW_COLUMNS:
            _reject("UNAPPROVED_RELATION")
        alias = table.alias_or_name.lower()
        if alias in relations:
            _reject("DUPLICATE_RELATION_ALIAS")
        relations[alias] = (table_name, VIEW_COLUMNS[table_name])
    if not relations:
        _reject("RELATION_REQUIRED")

    for node in root.walk():
        if isinstance(node, exp.Anonymous):
            if node.name.upper() not in SAFE_FUNCTIONS:
                _reject("UNAPPROVED_FUNCTION")
        elif isinstance(node, exp.Func) and not isinstance(node, _OPERATOR_NODE_TYPES):
            try:
                function_name = node.sql_name().upper()
            except (AttributeError, TypeError):
                function_name = ""
            if function_name not in SAFE_FUNCTIONS:
                _reject("UNAPPROVED_FUNCTION")
        if not isinstance(node, _ALLOWED_NODE_TYPES):
            _reject("UNSUPPORTED_AST_NODE")
        if isinstance(node, exp.Star):
            if not isinstance(node.parent, exp.Count):
                _reject("STAR_PROJECTION_FORBIDDEN")
        if isinstance(node, exp.Column) and not isinstance(node.this, exp.Star):
            column_name = node.name.lower()
            if node.catalog or (node.db and node.db.lower() != "analytics"):
                _reject("UNAPPROVED_SCHEMA_REFERENCE")
            if node.table:
                relation = relations.get(node.table.lower())
                if relation is None:
                    _reject("UNAPPROVED_SCHEMA_REFERENCE")
                if column_name not in relation[1]:
                    _reject("UNAPPROVED_COLUMN")
            else:
                matches = [rel for rel in relations.values() if column_name in rel[1]]
                if len(matches) != 1:
                    _reject("AMBIGUOUS_OR_UNAPPROVED_COLUMN")

    limit = None
    limit_node = root.args.get("limit")
    if limit_node is not None:
        value = limit_node.expression
        if not isinstance(value, exp.Literal) or value.is_string:
            _reject("LIMIT_MUST_BE_LITERAL")
        try:
            parsed_limit = int(value.this)
        except (ValueError, TypeError):
            _reject("LIMIT_MUST_BE_LITERAL")
        if not 1 <= parsed_limit <= MAX_ROWS:
            _reject("LIMIT_OUT_OF_RANGE")
        limit = parsed_limit
    offset = root.args.get("offset")
    if offset is not None:
        value = offset.expression
        if not isinstance(value, exp.Literal) or value.is_string:
            _reject("OFFSET_MUST_BE_LITERAL")
        try:
            offset_value = int(value.this)
        except (ValueError, TypeError):
            _reject("OFFSET_MUST_BE_INTEGER")
        if offset_value < 0 or offset_value > 10_000:
            _reject("OFFSET_OUT_OF_RANGE")

    try:
        prepared = sqlalchemy_text(sql)
    except Exception:
        _reject("SQL_PARAMETER_ERROR")
    supplied = parameters or {}
    required = set(prepared._bindparams)
    if set(supplied) != required:
        _reject("SQL_PARAMETER_MISMATCH")
    execution_sql = root.sql(dialect="postgres")
    if limit is None:
        bounded = root.copy()
        bounded.set("limit", exp.Limit(expression=exp.Literal.number(MAX_ROWS + 1)))
        execution_sql = bounded.sql(dialect="postgres")
    query_identity = json.dumps({"sql": sql, "parameters": supplied}, sort_keys=True, default=str, separators=(",", ":"))
    return ValidatedQuery(
        sql=sql,
        parameters=supplied,
        views=tuple(sorted({value[0] for value in relations.values()})),
        limit=limit,
        query_id=hashlib.sha256(query_identity.encode()).hexdigest()[:16],
        execution_sql=execution_sql,
    )
