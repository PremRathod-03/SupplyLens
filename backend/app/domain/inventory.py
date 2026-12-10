from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class ProjectionDay:
    date: date
    starting_inventory: int
    receipt_quantity: int
    demand_quantity: int
    ending_inventory: int
    shortage_quantity: int
    safety_stock: int
    safety_stock_breach: bool
    stockout: bool
    receipt_references: tuple[str, ...]
    demand_references: tuple[str, ...]


@dataclass(frozen=True)
class Projection:
    days: tuple[ProjectionDay, ...]
    first_shortage_date: date | None
    first_safety_stock_breach_date: date | None
    maximum_shortage: int
    shortage_days: int


def project_inventory(
    *,
    start_date: date,
    available_inventory: int,
    safety_stock: int,
    demand: Iterable[dict],
    receipts: Iterable[dict],
    horizon: int = 30,
) -> Projection:
    if not 1 <= horizon <= 90:
        raise ValueError("horizon must be between 1 and 90 days")
    demand_by_day: dict[date, list[dict]] = {}
    receipt_by_day: dict[date, list[dict]] = {}
    for row in demand:
        demand_by_day.setdefault(row["demand_date"], []).append(row)
    for row in receipts:
        receipt_by_day.setdefault(row["date"], []).append(row)
    current = available_inventory
    days: list[ProjectionDay] = []
    for offset in range(horizon):
        day = start_date + timedelta(days=offset)
        day_receipts = receipt_by_day.get(day, [])
        day_demand = demand_by_day.get(day, [])
        starting = current
        received = sum(int(x["quantity"]) for x in day_receipts)
        required = sum(int(x["quantity"]) for x in day_demand)
        current = current + received - required
        days.append(
            ProjectionDay(
                day,
                starting,
                received,
                required,
                current,
                max(0, -current),
                safety_stock,
                current < safety_stock,
                current < 0,
                tuple(x["reference"] for x in day_receipts),
                tuple(x["demand_id"] for x in day_demand),
            )
        )
    shortage = next((x.date for x in days if x.stockout), None)
    breach = next((x.date for x in days if x.safety_stock_breach), None)
    return Projection(
        tuple(days),
        shortage,
        breach,
        max((x.shortage_quantity for x in days), default=0),
        sum(x.stockout for x in days),
    )
