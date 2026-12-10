"""Canonical PostgreSQL tables, grouped by operational domain."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

warehouses = Table(
    "warehouses",
    metadata,
    Column("warehouse_id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("location", String, nullable=False),
    Column("status", String, nullable=False),
    CheckConstraint("status='ACTIVE'"),
)

suppliers = Table(
    "suppliers",
    metadata,
    Column("supplier_id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("region", String, nullable=False),
    Column("contact_email", String, nullable=False),
    Column("status", String, nullable=False),
    Column("procurement_category", String, nullable=False),
    Column("onboarded_at", Date, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("source_type", String, nullable=False),
    CheckConstraint("status IN ('ACTIVE','INACTIVE')"),
)

products = Table(
    "products",
    metadata,
    Column("sku_id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("category", String, nullable=False),
    Column("product_type", String, nullable=False),
    Column("description", String, nullable=False),
    Column("unit_of_measure", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("product_type IN ('FINISHED_PRODUCT','COMPONENT')"),
)

supplier_products = Table(
    "supplier_products",
    metadata,
    Column(
        "supplier_id",
        String,
        ForeignKey("suppliers.supplier_id"),
        index=True,
        primary_key=True,
    ),
    Column(
        "sku_id", String, ForeignKey("products.sku_id"), index=True, primary_key=True
    ),
    Column("approved", Boolean, nullable=False),
    Column("unit_cost", Numeric(14, 2), nullable=False),
    Column("currency", String, nullable=False),
    Column("lead_time_days", Integer, nullable=False),
    Column("minimum_order_quantity", Integer, nullable=False),
    Column("available_capacity", Integer, nullable=False),
    Column("capacity_period", String, nullable=False),
    Column("valid_from", Date, nullable=False),
    Column("valid_until", Date, nullable=False),
    CheckConstraint(
        "unit_cost>=0 AND currency='INR' AND lead_time_days>0 AND minimum_order_quantity>0 AND available_capacity>=0 AND valid_until>=valid_from"
    ),
)

bill_of_materials = Table(
    "bill_of_materials",
    metadata,
    Column(
        "parent_sku",
        String,
        ForeignKey("products.sku_id"),
        index=True,
        primary_key=True,
    ),
    Column(
        "component_sku",
        String,
        ForeignKey("products.sku_id"),
        index=True,
        primary_key=True,
    ),
    Column("quantity_per_unit", Integer, nullable=False),
    CheckConstraint("parent_sku<>component_sku AND quantity_per_unit>0"),
)

inventory_policies = Table(
    "inventory_policies",
    metadata,
    Column(
        "sku_id", String, ForeignKey("products.sku_id"), index=True, primary_key=True
    ),
    Column(
        "warehouse_id",
        String,
        ForeignKey("warehouses.warehouse_id"),
        index=True,
        primary_key=True,
    ),
    Column("safety_stock", Integer, nullable=False),
    Column("reorder_point", Integer, nullable=False),
    CheckConstraint("reorder_point>=safety_stock AND safety_stock>=0"),
)

contracts = Table(
    "contracts",
    metadata,
    Column("contract_id", String, primary_key=True),
    Column("version", Integer, primary_key=True),
    Column(
        "supplier_id",
        String,
        ForeignKey("suppliers.supplier_id"),
        index=True,
        nullable=False,
    ),
    Column("valid_from", Date, nullable=False),
    Column("valid_until", Date, nullable=False),
    Column("status", String, nullable=False),
    Column("delivery_terms", String, nullable=False),
    Column("payment_terms", String, nullable=False),
    Column("penalty_terms", String, nullable=False),
    CheckConstraint(
        "valid_until>=valid_from AND version>0 AND status IN ('ACTIVE','EXPIRED')"
    ),
)

purchase_orders = Table(
    "purchase_orders",
    metadata,
    Column("po_id", String, primary_key=True),
    Column(
        "supplier_id",
        String,
        ForeignKey("suppliers.supplier_id"),
        index=True,
        nullable=False,
    ),
    Column("order_date", Date, nullable=False),
    Column("currency", String, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("currency='INR' AND status IN ('OPEN','PARTIAL','CLOSED')"),
)

purchase_order_lines = Table(
    "purchase_order_lines",
    metadata,
    Column("po_line_id", String, primary_key=True),
    Column(
        "po_id", String, ForeignKey("purchase_orders.po_id"), index=True, nullable=False
    ),
    Column("sku_id", String, ForeignKey("products.sku_id"), index=True, nullable=False),
    Column(
        "warehouse_id",
        String,
        ForeignKey("warehouses.warehouse_id"),
        index=True,
        nullable=False,
    ),
    Column("ordered_qty", Integer, nullable=False),
    Column("unit_price", Numeric(14, 2), nullable=False),
    Column("due_date", Date, nullable=False),
    Column("status", String, nullable=False),
    CheckConstraint(
        "ordered_qty>0 AND unit_price>=0 AND status IN ('OPEN','PARTIAL','RECEIVED')"
    ),
)

shipments = Table(
    "shipments",
    metadata,
    Column("shipment_id", String, primary_key=True),
    Column(
        "po_line_id",
        String,
        ForeignKey("purchase_order_lines.po_line_id"),
        index=True,
        nullable=False,
    ),
    Column("shipped_qty", Integer, nullable=False),
    Column("dispatch_date", Date, nullable=False),
    Column("original_eta", Date, nullable=False),
    Column("current_eta", Date, nullable=False),
    Column("status", String, nullable=False),
    CheckConstraint(
        "shipped_qty>0 AND dispatch_date<=original_eta AND dispatch_date<=current_eta AND status IN ('IN_TRANSIT','PARTIAL','DELIVERED')"
    ),
)

goods_receipts = Table(
    "goods_receipts",
    metadata,
    Column("receipt_id", String, primary_key=True),
    Column(
        "shipment_id",
        String,
        ForeignKey("shipments.shipment_id"),
        index=True,
        nullable=False,
    ),
    Column(
        "po_line_id",
        String,
        ForeignKey("purchase_order_lines.po_line_id"),
        index=True,
        nullable=False,
    ),
    Column("received_qty", Integer, nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("status", String, nullable=False),
    CheckConstraint("received_qty>0 AND status='POSTED'"),
)

business_events = Table(
    "business_events",
    metadata,
    Column("event_id", String, primary_key=True),
    Column("event_type", String, nullable=False),
    Column("source_reference", String, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
)

inventory_ledger = Table(
    "inventory_ledger",
    metadata,
    Column("ledger_id", String, primary_key=True),
    Column("sku_id", String, ForeignKey("products.sku_id"), index=True, nullable=False),
    Column(
        "warehouse_id",
        String,
        ForeignKey("warehouses.warehouse_id"),
        index=True,
        nullable=False,
    ),
    Column("quantity_delta", Integer, nullable=False),
    Column("movement_type", String, nullable=False),
    Column("source_reference", String, nullable=False),
    Column(
        "event_id",
        String,
        ForeignKey("business_events.event_id"),
        index=True,
        nullable=False,
    ),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        "quantity_delta<>0 AND movement_type IN ('OPENING','RECEIPT','FULFILMENT','ADJUSTMENT','ASSEMBLY_CONSUMPTION','ASSEMBLY_PRODUCTION')"
    ),
    UniqueConstraint("event_id"),
)

inventory_reservations = Table(
    "inventory_reservations",
    metadata,
    Column("reservation_id", String, primary_key=True),
    Column("sku_id", String, ForeignKey("products.sku_id"), index=True, nullable=False),
    Column(
        "warehouse_id",
        String,
        ForeignKey("warehouses.warehouse_id"),
        index=True,
        nullable=False,
    ),
    Column("quantity", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("quantity>0 AND status IN ('ACTIVE','RELEASED','FULFILLED')"),
)

demand_records = Table(
    "demand_records",
    metadata,
    Column("demand_id", String, primary_key=True),
    Column("sku_id", String, ForeignKey("products.sku_id"), index=True, nullable=False),
    Column(
        "warehouse_id",
        String,
        ForeignKey("warehouses.warehouse_id"),
        index=True,
        nullable=False,
    ),
    Column("demand_date", Date, nullable=False),
    Column("quantity", Integer, nullable=False),
    Column("demand_type", String, nullable=False),
    CheckConstraint("quantity>0 AND demand_type IN ('HISTORICAL','PLANNED')"),
    UniqueConstraint("sku_id", "warehouse_id", "demand_date", "demand_type"),
)

inventory_snapshots = Table(
    "inventory_snapshots",
    metadata,
    Column("snapshot_id", String, primary_key=True),
    Column("sku_id", String, ForeignKey("products.sku_id"), index=True, nullable=False),
    Column(
        "warehouse_id",
        String,
        ForeignKey("warehouses.warehouse_id"),
        index=True,
        nullable=False,
    ),
    Column("on_hand", Integer, nullable=False),
    Column("reserved", Integer, nullable=False),
    Column("as_of", DateTime(timezone=True), nullable=False),
    CheckConstraint("on_hand>=reserved AND reserved>=0"),
    UniqueConstraint("sku_id", "warehouse_id", "as_of"),
)

invoices = Table(
    "invoices",
    metadata,
    Column("invoice_id", String, primary_key=True),
    Column(
        "supplier_id",
        String,
        ForeignKey("suppliers.supplier_id"),
        index=True,
        nullable=False,
    ),
    Column("invoice_number", String, nullable=False),
    Column("invoice_date", Date, nullable=False),
    Column("currency", String, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("currency='INR' AND status IN ('SUBMITTED','APPROVED','DISPUTED')"),
    UniqueConstraint("supplier_id", "invoice_number"),
)

invoice_lines = Table(
    "invoice_lines",
    metadata,
    Column("invoice_line_id", String, primary_key=True),
    Column(
        "invoice_id",
        String,
        ForeignKey("invoices.invoice_id"),
        index=True,
        nullable=False,
    ),
    Column(
        "po_line_id",
        String,
        ForeignKey("purchase_order_lines.po_line_id"),
        index=True,
        nullable=False,
    ),
    Column("invoiced_qty", Integer, nullable=False),
    Column("unit_price", Numeric(14, 2), nullable=False),
    Column("tax_amount", Numeric(14, 2), nullable=False),
    CheckConstraint("invoiced_qty>0 AND unit_price>=0 AND tax_amount>=0"),
)

documents = Table(
    "documents",
    metadata,
    Column("document_id", String, primary_key=True),
    Column("document_type", String, nullable=False),
    Column("related_entity_id", String, nullable=False),
    Column("storage_uri", String, nullable=False),
    Column("checksum", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("access_scope", String, nullable=False),
    Column("source_type", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("version>0"),
)

event_outbox = Table(
    "event_outbox",
    metadata,
    Column(
        "event_id",
        String,
        ForeignKey("business_events.event_id"),
        index=True,
        primary_key=True,
    ),
    Column("payload", JSONB, nullable=False),
    Column("status", String, nullable=False),
    CheckConstraint("status IN ('PENDING','PUBLISHED')"),
)

projection_sync_state = Table(
    "projection_sync_state",
    metadata,
    Column("projection", String, primary_key=True),
    Column(
        "last_event_id",
        String,
        ForeignKey("business_events.event_id"),
        index=True,
        nullable=False,
    ),
    Column("synchronized_at", DateTime(timezone=True), nullable=False),
)

dataset_manifests = Table(
    "dataset_manifests",
    metadata,
    Column("dataset_version", String, primary_key=True),
    Column("generator_version", String, nullable=False),
    Column("random_seed", Integer, nullable=False),
    Column("reference_date", Date, nullable=False),
    Column("source_type", String, nullable=False),
    Column("configuration", JSONB, nullable=False),
    Column("record_counts", JSONB, nullable=False),
    Column("checksum", String, nullable=False),
    Column("validation", JSONB, nullable=False),
    Column("scenarios", JSONB, nullable=False),
)

operational_state = Table(
    "operational_state",
    metadata,
    Column("state_id", String, primary_key=True),
    Column("version", Integer, nullable=False, unique=True),
    Column("baseline_checksum", String, nullable=False),
    Column("effective_at", DateTime(timezone=True), nullable=False),
    Column("status", String, nullable=False),
    CheckConstraint("status IN ('CURRENT','SUPERSEDED')"),
)

risk_alerts = Table(
    "risk_alerts",
    metadata,
    Column("risk_id", String, primary_key=True),
    Column("supplier_id", String, ForeignKey("suppliers.supplier_id"), nullable=True),
    Column("sku_id", String, ForeignKey("products.sku_id"), nullable=False),
    Column(
        "warehouse_id", String, ForeignKey("warehouses.warehouse_id"), nullable=False
    ),
    Column("score", Integer, nullable=False),
    Column("severity", String, nullable=False),
    Column("conditions", JSONB, nullable=False),
    Column("operational_version", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("first_detected_at", DateTime(timezone=True), nullable=False),
    Column("last_evaluated_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("score>=0 AND score<=100"),
    CheckConstraint("severity IN ('LOW','MEDIUM','HIGH','CRITICAL')"),
    CheckConstraint("status IN ('ACTIVE','RESOLVED','SUPERSEDED')"),
    UniqueConstraint("supplier_id", "sku_id", "warehouse_id", "operational_version"),
)

simulation_runs = Table(
    "simulation_runs",
    metadata,
    Column("simulation_id", String, primary_key=True),
    Column("baseline_version", Integer, nullable=False),
    Column("scenario_type", String, nullable=False),
    Column("parameters", JSONB, nullable=False),
    Column("result", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

phase2_events = Table(
    "phase2_events",
    metadata,
    Column("event_id", String, primary_key=True),
    Column("event_type", String, nullable=False),
    Column("schema_version", Integer, nullable=False),
    Column("source", String, nullable=False),
    Column("target_entity", String, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("ingested_at", DateTime(timezone=True), nullable=False),
    Column("status", String, nullable=False),
    Column("operational_version", Integer, nullable=False),
    CheckConstraint(
        "event_type IN ('SHIPMENT_DELAYED','SUPPLIER_OUTAGE','SUPPLIER_RECOVERED','DEMAND_SPIKE','PARTIAL_RECEIPT','GOODS_RECEIVED')"
    ),
    CheckConstraint("status IN ('APPLIED','REJECTED')"),
)

phase2_outbox = Table(
    "phase2_outbox",
    metadata,
    Column("job_id", String, primary_key=True),
    Column("event_id", String, ForeignKey("phase2_events.event_id"), nullable=False),
    Column("status", String, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("leased_until", DateTime(timezone=True), nullable=True),
    Column("last_error", String, nullable=True),
    CheckConstraint("status IN ('PENDING','PROCESSING','COMPLETED','FAILED')"),
)
Index(
    "ix_ledger_position_time",
    inventory_ledger.c.sku_id,
    inventory_ledger.c.warehouse_id,
    inventory_ledger.c.occurred_at,
)
