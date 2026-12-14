"""Discoverable, typed metadata for the structured retrieval tool surface."""

from dataclasses import dataclass
from typing import Type

from pydantic import BaseModel

from app.structured_retrieval.schemas import (
    AlternativeSuppliersInput,
    InventoryInput,
    InvoiceDiscrepancyInput,
    ProcurementSpendInput,
    ProjectionInput,
    PurchaseOrdersInput,
    RiskDetailsInput,
    ShipmentsInput,
    SupplierPerformanceInput,
)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_model: Type[BaseModel]
    output_schema: dict[str, str]
    supported_entity_types: tuple[str, ...]
    business_date_semantics: str
    authorization_requirements: tuple[str, ...]
    evidence_provenance: str
    expected_failure_classifications: tuple[str, ...]

    def public_schema(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_model.model_json_schema(),
            "output_schema": self.output_schema,
            "supported_entity_types": list(self.supported_entity_types),
            "business_date_semantics": self.business_date_semantics,
            "authorization_requirements": list(self.authorization_requirements),
            "evidence_provenance": self.evidence_provenance,
            "expected_failure_classifications": list(self.expected_failure_classifications),
        }


_COMMON_FAILURES = ("NOT_FOUND", "AMBIGUOUS_ENTITY", "INVALID_PARAMETERS", "SOURCE_UNAVAILABLE")
_AUTH = ("LOCAL_DEMO scope", "read-only business access")

TOOL_REGISTRY: dict[str, ToolDefinition] = {
    "get_inventory": ToolDefinition(
        "get_inventory", "Current canonical inventory position for one SKU and warehouse.", InventoryInput,
        {"ledger_on_hand": "integer units", "reserved": "integer units", "available": "integer units", "safety_stock": "integer units", "reorder_point": "integer units"},
        ("PRODUCT", "WAREHOUSE"), "Project business clock effective date; ledger is authoritative and snapshot drift is disclosed.", _AUTH,
        "inventory ledger, reservations, policy and source ledger IDs", _COMMON_FAILURES,
    ),
    "get_projected_inventory": ToolDefinition(
        "get_projected_inventory", "Daily deterministic availability projection using planned demand and scheduled receipts.", ProjectionInput,
        {"days": "daily inventory units", "first_shortage_date": "ISO date or null", "maximum_shortage": "integer units"},
        ("PRODUCT", "WAREHOUSE"), "Projection begins on the supplied or project effective business date.", _AUTH,
        "inventory position, planned demand IDs, shipment IDs and projection assumptions", _COMMON_FAILURES,
    ),
    "get_supplier_performance": ToolDefinition(
        "get_supplier_performance", "Deterministic OTIF and lead-time metrics for completed eligible purchase-order lines.", SupplierPerformanceInput,
        {"otif_percent": "percent or null", "eligible_completed_order_count": "count", "mean_lead_time_days": "days or null"},
        ("SUPPLIER",), "Defaults to the 90 days ending on the effective project business date.", _AUTH,
        "purchase-order, purchase-order-line, receipt and invoice IDs", _COMMON_FAILURES,
    ),
    "get_open_purchase_orders": ToolDefinition(
        "get_open_purchase_orders", "Purchase-order lines with ordered and outstanding quantities and Decimal prices.", PurchaseOrdersInput,
        {"ordered_qty": "integer units", "outstanding_qty": "integer units", "unit_price": "Decimal INR"},
        ("SUPPLIER", "PRODUCT", "WAREHOUSE", "PURCHASE_ORDER", "PURCHASE_ORDER_LINE"), "Date filters constrain canonical order_date; due_date is returned as the expected delivery date.", _AUTH,
        "purchase_orders, purchase_order_lines and goods_receipts primary keys", _COMMON_FAILURES,
    ),
    "get_delayed_shipments": ToolDefinition(
        "get_delayed_shipments", "Delayed, overdue or exactly identified shipment records with current outstanding quantity.", ShipmentsInput,
        {"outstanding_qty": "integer units", "original_eta": "ISO date", "current_eta": "ISO date"},
        ("SUPPLIER", "PRODUCT", "WAREHOUSE", "PURCHASE_ORDER", "PURCHASE_ORDER_LINE", "SHIPMENT"), "Date filters are evaluated against current and original ETA dates.", _AUTH,
        "shipments, linked order lines and receipts", _COMMON_FAILURES,
    ),
    "get_procurement_spend": ToolDefinition(
        "get_procurement_spend", "Ordered procurement value from canonical order-line quantities and Decimal unit prices.", ProcurementSpendInput,
        {"ordered_value": "Decimal INR across all matching lines", "ordered_quantity": "integer units", "line_count": "all matching lines; returned line details are capped at limit"},
        ("SUPPLIER", "PRODUCT", "WAREHOUSE"), "Date filters apply to purchase-order order_date.", _AUTH,
        "purchase orders and purchase-order line IDs", _COMMON_FAILURES,
    ),
    "get_invoice_discrepancies": ToolDefinition(
        "get_invoice_discrepancies", "Invoice matching outcomes and exact price/quantity evidence using the existing reconciliation engine.", InvoiceDiscrepancyInput,
        {"classification": "matching state", "price_delta": "Decimal INR", "quantity_delta": "integer units"},
        ("SUPPLIER", "PRODUCT", "WAREHOUSE", "PURCHASE_ORDER", "PURCHASE_ORDER_LINE", "INVOICE"), "Matching uses canonical receipt state; invoice_date is not substituted for payment date.", _AUTH,
        "invoice, invoice line, purchase-order line and receipt IDs", _COMMON_FAILURES,
    ),
    "get_alternative_suppliers": ToolDefinition(
        "get_alternative_suppliers", "Approved supplier candidates ranked by the existing deterministic feasibility service.", AlternativeSuppliersInput,
        {"feasible": "boolean only when required source data is available", "unit_cost": "Decimal INR", "lead_time_days": "days"},
        ("SUPPLIER", "PRODUCT", "CONTRACT"), "Required date defaults to four days after the project effective business date.", _AUTH,
        "approved supplier-product relationship and contract IDs", _COMMON_FAILURES,
    ),
    "get_risk_details": ToolDefinition(
        "get_risk_details", "Deterministic risk severity, score contributions, operational version and source records.", RiskDetailsInput,
        {"score": "integer severity indicator from 0 to 100; not a probability", "severity": "LOW, MEDIUM, HIGH or CRITICAL"},
        ("SUPPLIER", "PRODUCT", "WAREHOUSE"), "Returns the current persisted evaluation and effective business date.", _AUTH,
        "risk alert, inventory projection, shipment, supplier and operational version references", _COMMON_FAILURES,
    ),
}


def list_tools() -> list[dict]:
    return [TOOL_REGISTRY[name].public_schema() for name in sorted(TOOL_REGISTRY)]
