from collections import defaultdict
from datetime import date
from decimal import Decimal
from statistics import mean, median, pstdev


def calculate_supplier_metrics(
    supplier_id: str,
    *,
    orders: list[dict],
    lines: list[dict],
    receipts: list[dict],
    invoices: list[dict],
    start: date | None = None,
    end: date | None = None,
) -> dict:
    order_map = {x["po_id"]: x for x in orders if x["supplier_id"] == supplier_id}
    selected = [
        x
        for x in lines
        if x["po_id"] in order_map
        and (start is None or x["due_date"] >= start)
        and (end is None or x["due_date"] <= end)
    ]
    receipt_map: dict[str, int] = defaultdict(int)
    completion: dict[str, date] = {}
    for row in receipts:
        receipt_map[row["po_line_id"]] += row["received_qty"]
    for line in selected:
        quantity = 0
        for receipt in sorted(
            (x for x in receipts if x["po_line_id"] == line["po_line_id"]),
            key=lambda x: x["received_at"],
        ):
            quantity += receipt["received_qty"]
            if quantity >= line["ordered_qty"]:
                completion[line["po_line_id"]] = receipt["received_at"].date()
                break
    completed = [x for x in selected if x["po_line_id"] in completion]
    on_time = [x for x in completed if completion[x["po_line_id"]] <= x["due_date"]]
    lead_times = [
        (completion[x["po_line_id"]] - order_map[x["po_id"]]["order_date"]).days
        for x in completed
    ]
    late_delays = [
        (completion[x["po_line_id"]] - x["due_date"]).days
        for x in completed
        if completion[x["po_line_id"]] > x["due_date"]
    ]
    ordered = sum(
        (Decimal(x["ordered_qty"]) * x["unit_price"] for x in selected), Decimal(0)
    )
    received = sum(
        (
            Decimal(min(receipt_map[x["po_line_id"]], x["ordered_qty"]))
            * x["unit_price"]
            for x in selected
        ),
        Decimal(0),
    )
    invoiced = sum(
        (
            Decimal(x["invoiced_qty"]) * x["unit_price"]
            for x in invoices
            if any(
                y["po_line_id"] == x["po_line_id"] and y["po_id"] in order_map
                for y in lines
            )
        ),
        Decimal(0),
    )
    overdue = [
        x
        for x in selected
        if x["po_line_id"] not in completion and x["due_date"] < (end or date.today())
    ]
    return {
        "supplier_id": supplier_id,
        "otif_percent": (len(on_time) / len(completed) * 100) if completed else None,
        "otif_numerator": len(on_time),
        "otif_denominator": len(completed),
        "insufficient_data": len(completed) < 1,
        "average_lead_time_days": mean(lead_times) if lead_times else None,
        "median_lead_time_days": median(lead_times) if lead_times else None,
        "lead_time_stddev_days": pstdev(lead_times) if len(lead_times) > 1 else 0,
        "minimum_lead_time_days": min(lead_times) if lead_times else None,
        "maximum_lead_time_days": max(lead_times) if lead_times else None,
        "average_delay_days": mean(late_delays) if late_delays else 0,
        "ordered_quantity": sum(x["ordered_qty"] for x in selected),
        "received_quantity": sum(
            min(receipt_map[x["po_line_id"]], x["ordered_qty"]) for x in selected
        ),
        "outstanding_quantity": sum(
            max(0, x["ordered_qty"] - receipt_map[x["po_line_id"]]) for x in selected
        ),
        "completed_lines": len(completed),
        "partial_lines": sum(
            0 < receipt_map[x["po_line_id"]] < x["ordered_qty"] for x in selected
        ),
        "overdue_lines": len(overdue),
        "ordered_value": ordered,
        "received_value": received,
        "invoiced_value": invoiced,
        "period": {"start": start, "end": end},
    }
