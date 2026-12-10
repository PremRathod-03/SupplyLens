from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


class Supplier(BaseModel):
    supplier_id: str
    name: str
    region: str
    status: str
    procurement_category: str
    contact_email: str
    onboarded_at: date
    source_type: str
    approved_products: int


class Product(BaseModel):
    sku_id: str
    name: str
    category: str
    product_type: str
    description: str
    unit_of_measure: str


class Warehouse(BaseModel):
    warehouse_id: str
    name: str
    location: str
    status: str


class Order(BaseModel):
    po_id: str
    supplier_id: str
    order_date: date
    currency: str
    status: str
    ordered_qty: int
    destinations: str


class Shipment(BaseModel):
    shipment_id: str
    po_line_id: str
    po_id: str
    sku_id: str
    warehouse_id: str
    supplier_id: str
    shipped_qty: int
    dispatch_date: date
    original_eta: date
    current_eta: date
    status: str


class Invoice(BaseModel):
    invoice_id: str
    supplier_id: str
    invoice_number: str
    invoice_date: date
    currency: str
    status: str


class Stock(BaseModel):
    sku_id: str
    product_name: str
    warehouse_id: str
    on_hand: int
    reserved: int
    available: int
    safety_stock: int
    as_of: datetime


class Source(BaseModel):
    supplier_id: str
    sku_id: str
    name: str
    unit_cost: Decimal
    lead_time_days: int
    available_capacity: int


class SupplierDetail(Supplier):
    products: list[Source]


class ProductDetail(Product):
    sources: list[Source]


class Line(BaseModel):
    po_line_id: str
    sku_id: str
    warehouse_id: str
    ordered_qty: int
    unit_price: Decimal
    due_date: date
    status: str


class OrderDetail(Order):
    lines: list[Line]


class Summary(BaseModel):
    dataset_version: str
    source_type: str
    reference_date: date
    counts: dict[str, int]
