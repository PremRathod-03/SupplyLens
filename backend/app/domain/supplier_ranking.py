from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal


@dataclass(frozen=True)
class SupplierCandidate:
    supplier_id: str
    name: str
    feasible: bool
    reasons: tuple[str, ...]
    expected_delivery_date: date | None
    proposed_quantity: int
    unit_cost: Decimal | None
    weighted_score: float | None
    delivery_score: float | None
    reliability_score: float | None
    cost_score: float | None
    capacity_score: float | None


def rank_suppliers(
    *,
    sku_id: str,
    required_quantity: int,
    required_date: date,
    suppliers: list[dict],
    relationships: list[dict],
    outage_supplier_ids: set[str] | frozenset[str] = frozenset(),
    performance: dict[str, dict] | None = None,
    as_of: date | None = None,
) -> list[SupplierCandidate]:
    performance = performance or {}
    rows = []
    costs = [
        x["unit_cost"] for x in relationships if x["sku_id"] == sku_id and x["approved"]
    ]
    min_cost, max_cost = (min(costs), max(costs)) if costs else (Decimal(0), Decimal(0))
    for rel in sorted(
        (x for x in relationships if x["sku_id"] == sku_id and x["approved"]),
        key=lambda x: x["supplier_id"],
    ):
        supplier = next(x for x in suppliers if x["supplier_id"] == rel["supplier_id"])
        reasons = []
        delivery = (as_of or required_date) + timedelta(days=rel["lead_time_days"])
        if supplier["status"] != "ACTIVE":
            reasons.append("INACTIVE_SUPPLIER")
        if rel["supplier_id"] in outage_supplier_ids:
            reasons.append("SUPPLIER_OUTAGE")
        if required_quantity < rel["minimum_order_quantity"]:
            reasons.append("MINIMUM_ORDER_QUANTITY")
        if required_quantity > rel["available_capacity"]:
            reasons.append("INSUFFICIENT_CAPACITY")
        if delivery > required_date:
            reasons.append("DELIVERY_AFTER_REQUIRED_DATE")
        feasible = not reasons
        perf = performance.get(rel["supplier_id"], {})
        reliability = (
            (perf.get("otif_percent") or 0) / 100
            if perf.get("otif_percent") is not None
            else None
        )
        delivery_score = max(
            0,
            1
            - rel["lead_time_days"]
            / max(
                (x["lead_time_days"] for x in relationships if x["sku_id"] == sku_id),
                default=1,
            ),
        )
        cost_score = (
            1
            if max_cost == min_cost
            else float((max_cost - rel["unit_cost"]) / (max_cost - min_cost))
        )
        capacity_score = min(1, rel["available_capacity"] / max(required_quantity, 1))
        weighted = (
            0.35 * delivery_score
            + 0.30 * (reliability or 0)
            + 0.25 * cost_score
            + 0.10 * capacity_score
            if feasible
            else None
        )
        rows.append(
            SupplierCandidate(
                rel["supplier_id"],
                supplier["name"],
                feasible,
                tuple(reasons),
                delivery,
                required_quantity,
                rel["unit_cost"],
                weighted,
                delivery_score,
                reliability,
                cost_score,
                capacity_score,
            )
        )
    return sorted(
        rows, key=lambda x: (not x.feasible, -(x.weighted_score or -1), x.supplier_id)
    )
