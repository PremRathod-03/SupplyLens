from collections import defaultdict
from decimal import Decimal


def procurement_analytics(
    orders: list[dict],
    lines: list[dict],
    shipments: list[dict],
    receipts: list[dict],
    invoices: list[dict],
) -> dict:
    active = [x for x in orders if x["status"] != "CANCELLED"]
    active_ids = {x["po_id"] for x in active}
    active_lines = [x for x in lines if x["po_id"] in active_ids]
    receipt_by_line: defaultdict[str, int] = defaultdict(int)
    for x in receipts:
        receipt_by_line[x["po_line_id"]] += x["received_qty"]
    delayed = [x for x in shipments if x["current_eta"] > x["original_eta"]]
    outstanding = sum(
        max(0, x["ordered_qty"] - receipt_by_line[x["po_line_id"]])
        for x in active_lines
    )
    ordered_value = sum(
        (Decimal(x["ordered_qty"]) * x["unit_price"] for x in active_lines), Decimal(0)
    )
    received_value = sum(
        (
            Decimal(min(receipt_by_line[x["po_line_id"]], x["ordered_qty"]))
            * x["unit_price"]
            for x in active_lines
        ),
        Decimal(0),
    )
    inv_ids = {x["invoice_id"] for x in invoices}
    invoice_lines = [x for x in invoices if x["invoice_id"] in inv_ids]
    invoiced_value = sum(
        (Decimal(x["invoiced_qty"]) * x["unit_price"] for x in invoice_lines),
        Decimal(0),
    )
    suppliers: defaultdict[str, Decimal] = defaultdict(lambda: Decimal(0))
    by_po = {x["po_id"]: x["supplier_id"] for x in active}
    for x in active_lines:
        suppliers[by_po[x["po_id"]]] += Decimal(x["ordered_qty"]) * x["unit_price"]
    return {
        "open_purchase_orders": sum(x["status"] in {"OPEN", "PARTIAL"} for x in active),
        "open_po_lines": sum(x["status"] in {"OPEN", "PARTIAL"} for x in active_lines),
        "completed_purchase_orders": sum(x["status"] == "CLOSED" for x in active),
        "cancelled_purchase_orders": sum(x["status"] == "CANCELLED" for x in orders),
        "delayed_shipments": len(delayed),
        "outstanding_quantity": outstanding,
        "ordered_value": ordered_value,
        "received_goods_value": received_value,
        "invoiced_value": invoiced_value,
        "supplier_ordered_value": dict(suppliers),
    }
