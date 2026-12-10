from collections import defaultdict


def match_invoices(
    invoices: list[dict],
    invoice_lines: list[dict],
    orders: list[dict],
    po_lines: list[dict],
    receipts: list[dict],
) -> list[dict]:
    order_by_line = {
        x["po_line_id"]: next(y for y in orders if y["po_id"] == x["po_id"])
        for x in po_lines
    }
    line_by_id = {x["po_line_id"]: x for x in po_lines}
    received: defaultdict[str, int] = defaultdict(int)
    for x in receipts:
        received[x["po_line_id"]] += x["received_qty"]
    invoiced: defaultdict[str, int] = defaultdict(int)
    results = []
    seen = set()
    for invoice in invoices:
        current = [x for x in invoice_lines if x["invoice_id"] == invoice["invoice_id"]]
        reasons = []
        for item in current:
            line = line_by_id[item["po_line_id"]]
            order = order_by_line[item["po_line_id"]]
            invoiced[item["po_line_id"]] += item["invoiced_qty"]
            if invoice["supplier_id"] != order["supplier_id"]:
                reasons.append("SUPPLIER_MISMATCH")
            if item["unit_price"] != line["unit_price"]:
                reasons.append("PRICE_MISMATCH")
            if invoiced[item["po_line_id"]] > received[item["po_line_id"]]:
                reasons.append("QUANTITY_MISMATCH")
            if (invoice["supplier_id"], invoice["invoice_number"]) in seen:
                reasons.append("DUPLICATE_INVOICE")
            if received[item["po_line_id"]] == 0:
                reasons.append("PENDING_RECEIPT")
        seen.add((invoice["supplier_id"], invoice["invoice_number"]))
        unique = list(dict.fromkeys(reasons))
        classification = (
            "MATCHED"
            if not unique
            else "PENDING_RECEIPT"
            if unique == ["PENDING_RECEIPT"]
            else "REVIEW_REQUIRED"
        )
        if "DUPLICATE_INVOICE" in unique:
            classification = "DUPLICATE_INVOICE"
        elif "PRICE_MISMATCH" in unique and len(unique) == 1:
            classification = "PRICE_MISMATCH"
        elif "QUANTITY_MISMATCH" in unique and len(unique) == 1:
            classification = "QUANTITY_MISMATCH"
        results.append(
            {
                "invoice_id": invoice["invoice_id"],
                "classification": classification,
                "reasons": unique,
                "invoice_lines": [x["invoice_line_id"] for x in current],
            }
        )
    return results
