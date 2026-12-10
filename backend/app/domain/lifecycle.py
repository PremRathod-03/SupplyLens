"""Allowed forward transitions. Posting a complete delivery may skip PARTIAL."""

TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "purchase_orders": {
        "OPEN": {"PARTIAL", "CLOSED"},
        "PARTIAL": {"CLOSED"},
        "CLOSED": set(),
    },
    "purchase_order_lines": {
        "OPEN": {"PARTIAL", "RECEIVED"},
        "PARTIAL": {"RECEIVED"},
        "RECEIVED": set(),
    },
    "shipments": {
        "IN_TRANSIT": {"PARTIAL", "DELIVERED"},
        "PARTIAL": {"DELIVERED"},
        "DELIVERED": set(),
    },
    "inventory_reservations": {
        "ACTIVE": {"FULFILLED", "RELEASED"},
        "FULFILLED": set(),
        "RELEASED": set(),
    },
    "invoices": {
        "SUBMITTED": {"APPROVED", "DISPUTED"},
        "DISPUTED": {"APPROVED"},
        "APPROVED": set(),
    },
    "contracts": {"ACTIVE": {"EXPIRED"}, "EXPIRED": set()},
    "goods_receipts": {"POSTED": set()},
}


def transition(table: str, record: dict, target: str) -> None:
    current = record["status"]
    allowed = TRANSITIONS[table][current]
    if current != target and target not in allowed:
        raise ValueError(f"Invalid {table} transition from {current} to {target}")
    record["status"] = target
