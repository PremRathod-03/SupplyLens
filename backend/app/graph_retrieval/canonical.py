"""Canonical PostgreSQL snapshot and deterministic graph identity mapping."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection


@dataclass(frozen=True)
class GraphNode:
    label: str
    canonical_id: str
    properties: dict[str, Any]


@dataclass(frozen=True)
class GraphRelationship:
    relationship_type: str
    source_record_id: str
    start_label: str
    start_id: str
    end_label: str
    end_id: str
    properties: dict[str, Any]


@dataclass(frozen=True)
class CanonicalSnapshot:
    dataset_version: str
    operational_version: int
    nodes: tuple[GraphNode, ...]
    relationships: tuple[GraphRelationship, ...]

    @property
    def counts(self) -> dict[str, int]:
        return {"nodes": len(self.nodes), "relationships": len(self.relationships)}


def _rows(db: Connection, query: str) -> list[dict[str, Any]]:
    return [dict(row) for row in db.execute(text(query)).mappings().all()]


def load_snapshot(db: Connection) -> CanonicalSnapshot:
    """Read the graph source tables in one repeatable PostgreSQL snapshot."""
    dataset_version = db.execute(
        text("SELECT max(dataset_version) FROM dataset_manifests")
    ).scalar_one_or_none()
    if not dataset_version:
        raise RuntimeError("Canonical dataset manifest is unavailable")
    operational_version = int(
        db.execute(
            text("SELECT coalesce(max(version),0) FROM operational_state WHERE status='CURRENT'")
        ).scalar_one()
    )

    nodes: list[GraphNode] = []
    for row in _rows(db, """
        SELECT supplier_id,name,region,status,procurement_category FROM suppliers ORDER BY supplier_id
    """):
        canonical_id = str(row["supplier_id"])
        nodes.append(GraphNode("Supplier", canonical_id, row))
    for row in _rows(db, """
        SELECT sku_id,name,category,product_type,unit_of_measure FROM products ORDER BY sku_id
    """):
        nodes.append(GraphNode("Product", str(row["sku_id"]), row))
    for row in _rows(db, """
        SELECT warehouse_id,name,location,status FROM warehouses ORDER BY warehouse_id
    """):
        nodes.append(GraphNode("Warehouse", str(row["warehouse_id"]), row))
    for row in _rows(db, """
        SELECT contract_id,version,supplier_id,valid_from,valid_until,status,
               delivery_terms,payment_terms,penalty_terms
        FROM contracts ORDER BY contract_id,version
    """):
        canonical_id = f"{row['contract_id']}:{row['version']}"
        nodes.append(GraphNode("Contract", canonical_id, row))
    for row in _rows(db, """
        SELECT po_id,supplier_id,order_date,currency,status FROM purchase_orders ORDER BY po_id
    """):
        nodes.append(GraphNode("PurchaseOrder", str(row["po_id"]), row))

    relationships: list[GraphRelationship] = []
    for row in _rows(db, """
        SELECT sp.supplier_id,sp.sku_id,sp.approved,sp.valid_from,sp.valid_until,
               sp.lead_time_days,sp.minimum_order_quantity,sp.available_capacity,
               sp.capacity_period
        FROM supplier_products sp ORDER BY sp.supplier_id,sp.sku_id
    """):
        relationships.append(GraphRelationship(
            "SUPPLIES", f"{row['supplier_id']}:{row['sku_id']}",
            "Supplier", str(row["supplier_id"]), "Product", str(row["sku_id"]), row,
        ))
    for row in _rows(db, """
        SELECT parent_sku,component_sku,quantity_per_unit
        FROM bill_of_materials ORDER BY parent_sku,component_sku
    """):
        # Direction is component -> finished product, matching the business meaning.
        relationships.append(GraphRelationship(
            "COMPONENT_OF", f"{row['parent_sku']}:{row['component_sku']}",
            "Product", str(row["component_sku"]), "Product", str(row["parent_sku"]), row,
        ))
    for row in _rows(db, """
        SELECT sku_id,warehouse_id,safety_stock,reorder_point
        FROM inventory_policies ORDER BY sku_id,warehouse_id
    """):
        relationships.append(GraphRelationship(
            "STOCKED_AT", f"{row['sku_id']}:{row['warehouse_id']}",
            "Product", str(row["sku_id"]), "Warehouse", str(row["warehouse_id"]), row,
        ))
    for row in _rows(db, """
        SELECT contract_id,version,supplier_id,valid_from,valid_until,status
        FROM contracts ORDER BY contract_id,version
    """):
        relationships.append(GraphRelationship(
            "HAS_CONTRACT", f"{row['contract_id']}:{row['version']}",
            "Supplier", str(row["supplier_id"]), "Contract",
            f"{row['contract_id']}:{row['version']}", row,
        ))
    for row in _rows(db, """
        SELECT po_id,supplier_id FROM purchase_orders ORDER BY po_id
    """):
        relationships.append(GraphRelationship(
            "ISSUED_TO", str(row["po_id"]), "PurchaseOrder", str(row["po_id"]),
            "Supplier", str(row["supplier_id"]), row,
        ))
    for row in _rows(db, """
        SELECT po_id,po_line_id,sku_id,warehouse_id,ordered_qty,due_date,status
        FROM purchase_order_lines ORDER BY po_id,po_line_id
    """):
        relationships.append(GraphRelationship(
            "CONTAINS", str(row["po_line_id"]), "PurchaseOrder", str(row["po_id"]),
            "Product", str(row["sku_id"]), row,
        ))

    return CanonicalSnapshot(
        dataset_version=str(dataset_version),
        operational_version=operational_version,
        nodes=tuple(nodes),
        relationships=tuple(relationships),
    )
