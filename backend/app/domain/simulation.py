from dataclasses import asdict
from datetime import date, timedelta

from .inventory import project_inventory


def simulate_scenario(*, start_date: date, available_inventory: int, safety_stock: int,
                      demand: list[dict], receipts: list[dict], scenario_type: str,
                      horizon: int, delay_days: int = 0, demand_multiplier: int = 1,
                      alternative_receipt_quantity: int = 0,
                      alternative_receipt_day: int | None = None,
                      outage_supplier_id: str | None = None) -> dict:
    """Apply hypothetical changes to copied records and project three curves."""
    if horizon < 1 or horizon > 90:
        raise ValueError("horizon must be between 1 and 90")
    if delay_days < 0 or demand_multiplier < 1 or alternative_receipt_quantity < 0:
        raise ValueError("invalid scenario parameters")
    base_receipts = [dict(r) for r in receipts]
    baseline = project_inventory(start_date=start_date, available_inventory=available_inventory, safety_stock=safety_stock, demand=demand, receipts=base_receipts, horizon=horizon)
    changed_receipts = [dict(r) for r in base_receipts]
    changed_demand = [dict(r) for r in demand]
    if scenario_type in {"SHIPMENT_DELAYED", "COMBINED", "SIGNATURE"}:
        for row in changed_receipts:
            row["date"] = row["date"] + timedelta(days=delay_days)
    if scenario_type in {"SUPPLIER_OUTAGE", "COMBINED"} and outage_supplier_id:
        changed_receipts = [r for r in changed_receipts if r.get("supplier_id") != outage_supplier_id]
    if scenario_type in {"DEMAND_INCREASE", "COMBINED"}:
        for row in changed_demand:
            row["quantity"] = int(row["quantity"]) * demand_multiplier
    if scenario_type == "ALTERNATIVE_RECEIPT" and alternative_receipt_quantity:
        day = alternative_receipt_day if alternative_receipt_day is not None else 4
        changed_receipts.append({"date": start_date + timedelta(days=day), "quantity": alternative_receipt_quantity, "reference": "SIM-ALTERNATIVE"})
    disrupted = project_inventory(start_date=start_date, available_inventory=available_inventory, safety_stock=safety_stock, demand=changed_demand, receipts=changed_receipts, horizon=horizon)
    mitigated_receipts = list(changed_receipts)
    if alternative_receipt_quantity and scenario_type in {"SIGNATURE", "COMBINED"}:
        day = alternative_receipt_day if alternative_receipt_day is not None else 4
        mitigated_receipts.append({"date": start_date + timedelta(days=day), "quantity": alternative_receipt_quantity, "reference": "SIM-MITIGATION"})
    mitigated = project_inventory(start_date=start_date, available_inventory=available_inventory, safety_stock=safety_stock, demand=changed_demand, receipts=mitigated_receipts, horizon=horizon)
    return {"baseline": [asdict(x) for x in baseline.days], "delayed": [asdict(x) for x in disrupted.days], "mitigated": [asdict(x) for x in mitigated.days], "first_shortage_day": next((i for i, x in enumerate(disrupted.days) if x.stockout), None), "maximum_shortage": disrupted.maximum_shortage}


def simulate_signature(
    *,
    start_date: date,
    available_inventory: int = 40,
    safety_stock: int = 17,
    daily_demand: int = 10,
    shipment_qty: int = 60,
    original_eta_day: int = 3,
    delayed_eta_day: int = 8,
    alternative_qty: int = 30,
    alternative_day: int = 4,
    horizon: int = 9,
) -> dict:
    demand = [
        {
            "demand_id": f"SIM-DAY-{i}",
            "demand_date": start_date + timedelta(days=i),
            "quantity": daily_demand,
        }
        for i in range(1, horizon)
    ]

    def run(eta: int, extra: tuple[int, int] | None = None):
        receipts = [
            {
                "date": start_date + timedelta(days=eta),
                "quantity": shipment_qty,
                "reference": "SH0001",
            }
        ]
        if extra:
            receipts.append(
                {
                    "date": start_date + timedelta(days=extra[0]),
                    "quantity": extra[1],
                    "reference": "SIM-ALTERNATIVE",
                }
            )
        return project_inventory(
            start_date=start_date,
            available_inventory=available_inventory,
            safety_stock=safety_stock,
            demand=demand,
            receipts=receipts,
            horizon=horizon,
        )

    baseline, delayed, mitigated = (
        run(original_eta_day),
        run(delayed_eta_day),
        run(delayed_eta_day, (alternative_day, alternative_qty)),
    )
    return {
        "baseline": [asdict(x) for x in baseline.days],
        "delayed": [asdict(x) for x in delayed.days],
        "mitigated": [asdict(x) for x in mitigated.days],
        "first_shortage_day": next(
            (i for i, x in enumerate(delayed.days) if x.stockout), None
        ),
        "maximum_shortage": delayed.maximum_shortage,
    }
