from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.domain.inventory import project_inventory
from app.domain.risk_engine import score_risk
from app.domain.simulation import simulate_signature


def test_signature_projection_values():
    result = simulate_signature(start_date=date(2026, 10, 1))
    assert [x["ending_inventory"] for x in result["baseline"][:9]] == [
        40,
        30,
        20,
        70,
        60,
        50,
        40,
        30,
        20,
    ]
    assert [x["ending_inventory"] for x in result["delayed"][:9]] == [
        40,
        30,
        20,
        10,
        0,
        -10,
        -20,
        -30,
        20,
    ]
    assert result["first_shortage_day"] == 5
    assert result["maximum_shortage"] == 30
    assert result["mitigated"][5]["ending_inventory"] == 20


def test_risk_weights_and_boundaries():
    projection = project_inventory(
        start_date=date(2026, 10, 1),
        available_inventory=0,
        safety_stock=10,
        demand=[{"demand_id": "d", "demand_date": date(2026, 10, 1), "quantity": 1}],
        receipts=[],
        horizon=1,
    )
    result = score_risk(
        supplier_id="S014",
        sku_id="SKU023",
        warehouse_id="WH001",
        projection=projection,
        delayed_supply=True,
        has_alternative=False,
        otif_percent=70,
        otif_sample=5,
        horizon=30,
        operational_version=0,
        calculated_at=datetime(2026, 10, 1, tzinfo=ZoneInfo("Asia/Kolkata")),
    )
    assert result.score == 100
    assert result.severity == "CRITICAL"
    assert result.conditions["projected_stockout"]["points"] == 40


def test_projection_rejects_unsafe_horizon():
    try:
        project_inventory(
            start_date=date.today(),
            available_inventory=1,
            safety_stock=0,
            demand=[],
            receipts=[],
            horizon=91,
        )
    except ValueError as error:
        assert "horizon" in str(error)
    else:
        raise AssertionError("invalid horizon accepted")
