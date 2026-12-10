"""Parameterized reads against fixed, allowlisted business views."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import text

from app.ingestion.dataset import counts
from app.schemas import business as schema

router = APIRouter(prefix="/api/v1")


class Filters:
    def __init__(
        self,
        page: int = Query(1, ge=1),
        page_size: int = Query(25, ge=1, le=100),
        q: str = "",
        sku_id: str = "",
        warehouse_id: str = "",
        supplier_id: str = "",
        status: str = "",
        sort: str = "",
    ):
        self.page = page
        self.page_size = page_size
        self.q = q
        self.exact = {
            "sku_id": sku_id,
            "warehouse_id": warehouse_id,
            "supplier_id": supplier_id,
            "status": status,
        }
        self.sort = sort


SUPPLIERS = """SELECT s.*, (SELECT count(*) FROM supplier_products x WHERE x.supplier_id=s.supplier_id AND approved) approved_products FROM suppliers s"""
PRODUCTS = """SELECT * FROM products"""
WAREHOUSES = """SELECT * FROM warehouses"""
ORDERS = """SELECT p.*,sum(l.ordered_qty) ordered_qty,string_agg(DISTINCT l.warehouse_id, ', ' ORDER BY l.warehouse_id) destinations FROM purchase_orders p JOIN purchase_order_lines l USING(po_id) GROUP BY p.po_id"""
SHIPMENTS = """SELECT s.*,l.po_id,l.sku_id,l.warehouse_id,p.supplier_id FROM shipments s JOIN purchase_order_lines l USING(po_line_id) JOIN purchase_orders p USING(po_id)"""
INVOICES = """SELECT * FROM invoices"""
INVENTORY = """SELECT s.sku_id,p.name product_name,s.warehouse_id,on_hand,reserved,on_hand-reserved available,safety_stock,as_of FROM inventory_snapshots s JOIN products p USING(sku_id) JOIN inventory_policies ip USING(sku_id,warehouse_id)"""


def listing(request: Request, sql: str, fields: list[str], f: Filters):
    sort = f.sort.lstrip("-") or fields[0]
    if sort not in fields:
        raise HTTPException(422, "Unsupported sort column")
    conditions = []
    params: dict = {"limit": f.page_size, "offset": (f.page - 1) * f.page_size}
    for key, value in f.exact.items():
        if value:
            if key not in fields:
                raise HTTPException(422, "Unsupported filter")
            conditions.append(f"{key}=:{key}")
            params[key] = value
    if f.q:
        searchable = [
            key
            for key in fields
            if key
            in {
                "name",
                "sku_id",
                "supplier_id",
                "po_id",
                "product_name",
                "shipment_id",
                "invoice_id",
                "warehouse_id",
            }
        ]
        conditions.append(
            "(" + " OR ".join(f"{key} ILIKE :query" for key in searchable) + ")"
        )
        params["query"] = f"%{f.q}%"
    source = f" FROM ({sql}) dataset"
    if conditions:
        source += " WHERE " + " AND ".join(conditions)
    order = sort + (" DESC" if f.sort.startswith("-") else " ASC") + ", " + fields[0]
    if "as_of" in fields:
        order += ", warehouse_id"
    with request.app.state.db.sql.connect() as db:
        total = db.scalar(text("SELECT count(*)" + source), params)
        rows = (
            db.execute(
                text(
                    "SELECT *"
                    + source
                    + " ORDER BY "
                    + order
                    + " LIMIT :limit OFFSET :offset"
                ),
                params,
            )
            .mappings()
            .all()
        )
    return {"items": rows, "total": total, "page": f.page, "page_size": f.page_size}


def detail(request, sql, key, value, related_sql, relation):
    with request.app.state.db.sql.connect() as db:
        row = (
            db.execute(text(f"SELECT * FROM ({sql}) d WHERE {key}=:id"), {"id": value})
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise HTTPException(404, "Record not found")
        related = db.execute(text(related_sql), {"id": value}).mappings().all()
    return {**row, relation: related}


@router.get("/suppliers", response_model=schema.Page[schema.Supplier])
def list_suppliers(request: Request, f: Filters = Depends()):
    return listing(request, SUPPLIERS, list(schema.Supplier.model_fields), f)


@router.get("/products", response_model=schema.Page[schema.Product])
def list_products(request: Request, f: Filters = Depends()):
    return listing(request, PRODUCTS, list(schema.Product.model_fields), f)


@router.get("/warehouses", response_model=schema.Page[schema.Warehouse])
def list_warehouses(request: Request, f: Filters = Depends()):
    return listing(request, WAREHOUSES, list(schema.Warehouse.model_fields), f)


@router.get("/purchase-orders", response_model=schema.Page[schema.Order])
def list_orders(request: Request, f: Filters = Depends()):
    return listing(request, ORDERS, list(schema.Order.model_fields), f)


@router.get("/shipments", response_model=schema.Page[schema.Shipment])
def list_shipments(request: Request, f: Filters = Depends()):
    return listing(request, SHIPMENTS, list(schema.Shipment.model_fields), f)


@router.get("/invoices", response_model=schema.Page[schema.Invoice])
def list_invoices(request: Request, f: Filters = Depends()):
    return listing(request, INVOICES, list(schema.Invoice.model_fields), f)


@router.get("/inventory", response_model=schema.Page[schema.Stock])
def list_inventory(request: Request, f: Filters = Depends()):
    return listing(request, INVENTORY, list(schema.Stock.model_fields), f)


@router.get("/suppliers/{supplier_id}", response_model=schema.SupplierDetail)
def supplier(request: Request, supplier_id: str):
    return detail(
        request,
        SUPPLIERS,
        "supplier_id",
        supplier_id,
        "SELECT x.*,p.name FROM supplier_products x JOIN products p USING(sku_id) WHERE supplier_id=:id AND approved ORDER BY sku_id",
        "products",
    )


@router.get("/products/{sku_id}", response_model=schema.ProductDetail)
def product(request: Request, sku_id: str):
    return detail(
        request,
        PRODUCTS,
        "sku_id",
        sku_id,
        "SELECT x.*,s.name FROM supplier_products x JOIN suppliers s USING(supplier_id) WHERE sku_id=:id AND approved ORDER BY supplier_id",
        "sources",
    )


@router.get("/purchase-orders/{po_id}", response_model=schema.OrderDetail)
def purchase_order(request: Request, po_id: str):
    return detail(
        request,
        ORDERS,
        "po_id",
        po_id,
        "SELECT * FROM purchase_order_lines WHERE po_id=:id ORDER BY po_line_id",
        "lines",
    )


@router.get("/dataset/summary", response_model=schema.Summary)
def summary(request: Request):
    with request.app.state.db.sql.connect() as db:
        row = (
            db.execute(
                text(
                    "SELECT dataset_version,source_type,reference_date FROM dataset_manifests"
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise HTTPException(404, "Dataset has not been seeded")
        return {**row, "counts": counts(db)}


@router.get("/invoices/{invoice_id}/evidence")
def invoice_evidence(request: Request, invoice_id: str):
    with request.app.state.db.sql.connect() as db:
        lines = db.execute(text("""
            SELECT i.invoice_line_id, p.po_id, p.po_line_id, p.sku_id, p.ordered_qty,
                   i.invoiced_qty, coalesce(r.received, 0) received_qty,
                   p.unit_price order_price, i.unit_price invoice_price, i.tax_amount,
                   coalesce(r.refs, '') receipts
            FROM invoice_lines i JOIN purchase_order_lines p USING(po_line_id)
            LEFT JOIN LATERAL (
                SELECT sum(received_qty) received, string_agg(receipt_id, ', ' ORDER BY receipt_id) refs
                FROM goods_receipts WHERE po_line_id = p.po_line_id
            ) r ON true
            WHERE i.invoice_id=:invoice ORDER BY i.invoice_line_id
        """), {"invoice": invoice_id}).mappings().all()
    return {"items": lines}
