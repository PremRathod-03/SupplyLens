from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class RiskResult:
    risk_id: str
    supplier_id: str | None
    sku_id: str
    warehouse_id: str
    score: int
    severity: str
    conditions: dict
    horizon: int
    first_shortage_date: date | None
    operational_version: int
    calculated_at: datetime


def score_risk(
    *,
    supplier_id: str | None,
    sku_id: str,
    warehouse_id: str,
    projection,
    delayed_supply: bool,
    has_alternative: bool,
    otif_percent: float | None,
    otif_sample: int,
    horizon: int,
    operational_version: int,
    calculated_at: datetime,
) -> RiskResult:
    conditions = {
        "projected_stockout": {
            "active": projection.first_shortage_date is not None,
            "points": 40 if projection.first_shortage_date else 0,
        },
        "safety_stock_breach": {
            "active": projection.first_shortage_date is None
            and projection.first_safety_stock_breach_date is not None,
            "points": 20
            if projection.first_shortage_date is None
            and projection.first_safety_stock_breach_date
            else 0,
        },
        "delayed_or_overdue_supply": {
            "active": delayed_supply,
            "points": 25 if delayed_supply else 0,
        },
        "no_active_alternative": {
            "active": not has_alternative,
            "points": 20 if not has_alternative else 0,
        },
        "poor_recent_performance": {
            "active": otif_percent is not None
            and otif_sample >= 5
            and otif_percent < 80,
            "points": 15
            if otif_percent is not None and otif_sample >= 5 and otif_percent < 80
            else 0,
            "unknown": otif_percent is None or otif_sample < 5,
        },
    }
    score = min(100, sum(x["points"] for x in conditions.values()))
    severity = (
        "LOW"
        if score < 25
        else "MEDIUM"
        if score < 50
        else "HIGH"
        if score < 75
        else "CRITICAL"
    )
    risk_id = f"{supplier_id or 'ANY'}:{sku_id}:{warehouse_id}"
    return RiskResult(
        risk_id,
        supplier_id,
        sku_id,
        warehouse_id,
        score,
        severity,
        conditions,
        horizon,
        projection.first_shortage_date,
        operational_version,
        calculated_at,
    )
