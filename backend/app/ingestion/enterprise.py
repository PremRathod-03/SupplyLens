"""Deterministic Arbor Furniture baseline. All calendar offsets use local business days."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from random import Random
from typing import Any
from zoneinfo import ZoneInfo

from faker import Faker

from app.db.models.enterprise import metadata
from app.domain.lifecycle import transition

VERSION = "arbor-1.0"
GENERATOR = "1.0"
REFERENCE = date(2026, 10, 1)
LOCAL = ZoneInfo("Asia/Kolkata")
Rows = dict[str, list[dict[str, Any]]]


def generate(seed: int = 42, reference: date = REFERENCE) -> Rows:
    rng = Random(seed)
    fake = Faker("en_IN")
    fake.seed_instance(seed)
    data: Rows = {name: [] for name in metadata.tables}

    def add(table: str, **values: Any):
        data[table].append(values)
        return values

    def day(offset: int) -> date:
        return reference + timedelta(days=offset)

    def stamp(offset: int, hour: int = 12) -> datetime:
        return datetime.combine(day(offset), time(hour), LOCAL)

    def movement(sku: str, wh: str, qty: int, kind: str, source: str, when: datetime):
        n = len(data["inventory_ledger"]) + 1
        event = f"EV{n:06}"
        add(
            "business_events",
            event_id=event,
            event_type=kind,
            source_reference=source,
            occurred_at=when,
        )
        add(
            "inventory_ledger",
            ledger_id=f"MV{n:06}",
            sku_id=sku,
            warehouse_id=wh,
            quantity_delta=qty,
            movement_type=kind,
            source_reference=source,
            event_id=event,
            occurred_at=when,
        )

    warehouses = ["WH001", "WH002", "WH003"]
    cities = ["Bengaluru", "Mumbai", "Delhi NCR"]
    for wh, city in zip(warehouses, cities, strict=True):
        add(
            "warehouses",
            warehouse_id=wh,
            name=f"{city} Distribution Centre",
            location=city,
            status="ACTIVE",
        )
    suppliers = [f"S{i:03}" for i in range(1, 31)]
    for i, s in enumerate(suppliers):
        add(
            "suppliers",
            supplier_id=s,
            name=f"Arbor {fake.last_name()} {['Furnishings', 'Woodworks', 'Industrial Supply'][i % 3]} {i + 1:02}",
            region=cities[i % 3],
            contact_email=f"orders.{s.lower()}@example.invalid",
            status="INACTIVE" if i == 29 else "ACTIVE",
            procurement_category="Furniture and assembly materials",
            onboarded_at=day(-900 + i * 7),
            created_at=stamp(-900 + i * 7),
            source_type="SYNTHETIC",
        )
        add(
            "contracts",
            contract_id=f"CT{i + 1:03}",
            version=1,
            supplier_id=s,
            valid_from=day(-365),
            valid_until=day(-1 if i == 29 else 365),
            status="EXPIRED" if i == 29 else "ACTIVE",
            delivery_terms="Notify Arbor within 24 hours of an expected delivery delay.",
            payment_terms=f"Net {[30, 45, 60][i % 3]} days",
            penalty_terms="Late deliveries incur a 1% credit after five days.",
        )
    categories = [
        "Dining chair",
        "Office chair",
        "Lounge chair",
        "Dining table",
        "Coffee table",
        "Desk",
        "Cabinet",
        "Shelving",
        "Storage bench",
    ]
    components = [
        "Metal frame",
        "Wooden frame",
        "Fabric",
        "Foam",
        "Wood panel",
        "Hardware",
        "Fitting",
    ]
    sku_list = [f"SKU{i:03}" for i in range(1, 101)]
    sources: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for i, sku in enumerate(sku_list):
        finished = i < 75
        cat = (
            (categories[i % 9] if finished else components[(i - 75) % 7])
            if sku != "SKU023"
            else "Dining chair"
        )
        add(
            "products",
            sku_id=sku,
            name=f"{['Malabar', 'Deccan', 'Konkan', 'Nilgiri'][i % 4]} {cat} {i + 1:02}",
            category=cat,
            product_type="FINISHED_PRODUCT" if finished else "COMPONENT",
            description=f"{cat} for the Arbor distribution catalogue",
            unit_of_measure="metre" if cat == "Fabric" else "each",
            created_at=stamp(-400),
        )
        partners = [suppliers[i % 29]]
        if i % 4:
            partners.append(suppliers[(i + 8) % 29])
        if sku == "SKU023":
            partners = ["S014", "S021"]
        for j, s in enumerate(partners):
            link = add(
                "supplier_products",
                supplier_id=s,
                sku_id=sku,
                approved=True,
                unit_cost=Decimal((180000 if finished else 8000) + i * 2371 + j * 12500)
                / 100,
                currency="INR",
                lead_time_days=4
                if (s, sku) == ("S021", "SKU023")
                else 3 + (i + j) % 12,
                minimum_order_quantity=5,
                available_capacity=45 + i,
                capacity_period="WEEK",
                valid_from=day(-365),
                valid_until=day(365),
            )
            sources[s].append(link)
        for wh in warehouses:
            add(
                "inventory_policies",
                sku_id=sku,
                warehouse_id=wh,
                safety_stock=10 + i % 15,
                reorder_point=35 + i % 15,
            )
        if finished and i % 5 == 0:
            for offset in [0, 1]:
                add(
                    "bill_of_materials",
                    parent_sku=sku,
                    component_sku=sku_list[75 + (i + offset) % 25],
                    quantity_per_unit=1 + offset,
                )
    # Reserve the signature SKU/warehouse pair for its dedicated order.
    for i in range(400):
        demo = i == 0
        s = "S014" if demo else suppliers[(i - 1) % 29]
        placed = -4 if demo else -rng.randint(3, 86)
        po = f"PO{i + 1:04}"
        order = add(
            "purchase_orders",
            po_id=po,
            supplier_id=s,
            order_date=day(placed),
            created_at=stamp(placed, 8),
            currency="INR",
            status="OPEN",
        )
        statuses = []
        for j in range(3 if i < 200 else 2):
            special = demo and j == 0
            link = (
                next(x for x in sources[s] if x["sku_id"] == "SKU023")
                if special
                else rng.choice(sources[s])
            )
            sku = link["sku_id"]
            wh = (
                "WH001"
                if special
                else rng.choice(warehouses[1:] if sku == "SKU023" else warehouses)
            )
            qty = 60 if special else rng.randrange(20, 121, 5)
            due = 3 if special else placed + link["lead_time_days"]
            line = add(
                "purchase_order_lines",
                po_line_id=f"PL{len(data['purchase_order_lines']) + 1:04}",
                po_id=po,
                sku_id=sku,
                warehouse_id=wh,
                ordered_qty=qty,
                unit_price=link["unit_cost"],
                due_date=day(due),
                status="OPEN",
            )
            portions = [qty] if special or i % 8 else [qty // 2, qty - qty // 2]
            received = 0
            for k, portion in enumerate(portions):
                eta = due + k
                arrival = eta + (
                    0 if special else (3 if (i + int(s[1:])) % 7 == 0 else 0)
                )
                ship = add(
                    "shipments",
                    shipment_id=f"SH{len(data['shipments']) + 1:04}",
                    po_line_id=line["po_line_id"],
                    shipped_qty=portion,
                    dispatch_date=day(placed + 1),
                    original_eta=day(eta),
                    current_eta=day(arrival),
                    status="IN_TRANSIT",
                )
                if arrival <= 0:
                    posted = portion // 2 if (i % 31 == 1 and k == 0) else portion
                    receipt = add(
                        "goods_receipts",
                        receipt_id=f"GR{len(data['goods_receipts']) + 1:04}",
                        shipment_id=ship["shipment_id"],
                        po_line_id=line["po_line_id"],
                        received_qty=posted,
                        received_at=stamp(arrival, 9),
                        status="POSTED",
                    )
                    received += posted
                    transition(
                        "shipments",
                        ship,
                        "DELIVERED" if posted == portion else "PARTIAL",
                    )
                    movement(
                        sku,
                        wh,
                        posted,
                        "RECEIPT",
                        receipt["receipt_id"],
                        receipt["received_at"],
                    )
            transition(
                "purchase_order_lines",
                line,
                "RECEIVED" if received == qty else "PARTIAL" if received else "OPEN",
            )
            statuses.append(line["status"])
        transition(
            "purchase_orders",
            order,
            "CLOSED"
            if all(x == "RECEIVED" for x in statuses)
            else "OPEN"
            if all(x == "OPEN" for x in statuses)
            else "PARTIAL",
        )
    for i, sku in enumerate(sku_list):
        for w, wh in enumerate(warehouses):
            demo = (sku, wh) == ("SKU023", "WH001")
            total = 0
            for offset in range(-89, 31):
                # Finished goods sell more frequently; weekends and market size shift demand.
                qty = (
                    10
                    if demo
                    else max(
                        1,
                        (5 if i < 75 else 1)
                        + (i % 6)
                        - w
                        + rng.randint(-2, 2)
                        + (2 if day(offset).weekday() > 4 else 0),
                    )
                )
                historical = offset <= 0
                record = add(
                    "demand_records",
                    demand_id=f"D{len(data['demand_records']) + 1:06}",
                    sku_id=sku,
                    warehouse_id=wh,
                    demand_date=day(offset),
                    quantity=qty,
                    demand_type="HISTORICAL" if historical else "PLANNED",
                )
                if historical:
                    total += qty
                    movement(
                        sku,
                        wh,
                        -qty,
                        "FULFILMENT",
                        record["demand_id"],
                        stamp(offset, 16),
                    )
            movement(
                sku,
                wh,
                total + (45 if demo else rng.randint(20, 120)),
                "OPENING",
                f"OPEN-{sku}-{wh}",
                stamp(-90, 8),
            )
            add(
                "inventory_reservations",
                reservation_id=f"RS{i:03}{w}",
                sku_id=sku,
                warehouse_id=wh,
                quantity=5 if demo else 1 + rng.randrange(9),
                status="ACTIVE",
                created_at=stamp(0, 17),
            )
    balances: dict[tuple[str, str], int] = defaultdict(int)
    for m in data["inventory_ledger"]:
        balances[m["sku_id"], m["warehouse_id"]] += m["quantity_delta"]
    for r in data["inventory_reservations"]:
        sku, wh = r["sku_id"], r["warehouse_id"]
        add(
            "inventory_snapshots",
            snapshot_id=f"SN-{sku}-{wh}",
            sku_id=sku,
            warehouse_id=wh,
            on_hand=balances[sku, wh],
            reserved=r["quantity"],
            as_of=stamp(0, 23),
        )
    lines = {x["po_line_id"]: x for x in data["purchase_order_lines"]}
    orders = {x["po_id"]: x for x in data["purchase_orders"]}
    # Two separate invoices cover each of 300 receipts.
    for i in range(600):
        receipt = data["goods_receipts"][i // 2]
        line = lines[receipt["po_line_id"]]
        supplier = orders[line["po_id"]]["supplier_id"]
        inv = f"INV{i + 1:04}"
        qty = (
            receipt["received_qty"] // 2
            if i % 2 == 0
            else receipt["received_qty"] - receipt["received_qty"] // 2
        )
        add(
            "invoices",
            invoice_id=inv,
            supplier_id=supplier,
            invoice_number=f"ARB-{i + 1:06}",
            invoice_date=receipt["received_at"].date(),
            currency="INR",
            status="APPROVED",
            created_at=receipt["received_at"],
        )
        add(
            "invoice_lines",
            invoice_line_id=f"IL{i + 1:04}",
            invoice_id=inv,
            po_line_id=line["po_line_id"],
            invoiced_qty=qty,
            unit_price=line["unit_price"],
            tax_amount=(qty * line["unit_price"] * Decimal("0.18")).quantize(
                Decimal("0.01")
            ),
        )
    return data
