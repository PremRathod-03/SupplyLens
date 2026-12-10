"""Create the canonical enterprise schema."""

from alembic import op

revision = "001_enterprise"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
CREATE TABLE business_events (
	event_id VARCHAR NOT NULL, 
	event_type VARCHAR NOT NULL, 
	source_reference VARCHAR NOT NULL, 
	occurred_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (event_id)
)

;

CREATE TABLE dataset_manifests (
	dataset_version VARCHAR NOT NULL, 
	generator_version VARCHAR NOT NULL, 
	random_seed INTEGER NOT NULL, 
	reference_date DATE NOT NULL, 
	source_type VARCHAR NOT NULL, 
	configuration JSONB NOT NULL, 
	record_counts JSONB NOT NULL, 
	checksum VARCHAR NOT NULL, 
	validation JSONB NOT NULL, 
	scenarios JSONB NOT NULL, 
	PRIMARY KEY (dataset_version)
)

;

CREATE TABLE documents (
	document_id VARCHAR NOT NULL, 
	document_type VARCHAR NOT NULL, 
	related_entity_id VARCHAR NOT NULL, 
	storage_uri VARCHAR NOT NULL, 
	checksum VARCHAR NOT NULL, 
	version INTEGER NOT NULL, 
	access_scope VARCHAR NOT NULL, 
	source_type VARCHAR NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (document_id), 
	CHECK (version>0)
)

;

CREATE TABLE products (
	sku_id VARCHAR NOT NULL, 
	name VARCHAR NOT NULL, 
	category VARCHAR NOT NULL, 
	product_type VARCHAR NOT NULL, 
	description VARCHAR NOT NULL, 
	unit_of_measure VARCHAR NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (sku_id), 
	CHECK (product_type IN ('FINISHED_PRODUCT','COMPONENT'))
)

;

CREATE TABLE suppliers (
	supplier_id VARCHAR NOT NULL, 
	name VARCHAR NOT NULL, 
	region VARCHAR NOT NULL, 
	contact_email VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	procurement_category VARCHAR NOT NULL, 
	onboarded_at DATE NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	source_type VARCHAR NOT NULL, 
	PRIMARY KEY (supplier_id), 
	CHECK (status IN ('ACTIVE','INACTIVE'))
)

;

CREATE TABLE warehouses (
	warehouse_id VARCHAR NOT NULL, 
	name VARCHAR NOT NULL, 
	location VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	PRIMARY KEY (warehouse_id), 
	CHECK (status='ACTIVE')
)

;

CREATE TABLE bill_of_materials (
	parent_sku VARCHAR NOT NULL, 
	component_sku VARCHAR NOT NULL, 
	quantity_per_unit INTEGER NOT NULL, 
	PRIMARY KEY (parent_sku, component_sku), 
	CHECK (parent_sku<>component_sku AND quantity_per_unit>0), 
	FOREIGN KEY(parent_sku) REFERENCES products (sku_id), 
	FOREIGN KEY(component_sku) REFERENCES products (sku_id)
)

;
CREATE INDEX ix_bill_of_materials_component_sku ON bill_of_materials (component_sku);
CREATE INDEX ix_bill_of_materials_parent_sku ON bill_of_materials (parent_sku);

CREATE TABLE contracts (
	contract_id VARCHAR NOT NULL, 
	version INTEGER NOT NULL, 
	supplier_id VARCHAR NOT NULL, 
	valid_from DATE NOT NULL, 
	valid_until DATE NOT NULL, 
	status VARCHAR NOT NULL, 
	delivery_terms VARCHAR NOT NULL, 
	payment_terms VARCHAR NOT NULL, 
	penalty_terms VARCHAR NOT NULL, 
	PRIMARY KEY (contract_id, version), 
	CHECK (valid_until>=valid_from AND version>0 AND status IN ('ACTIVE','EXPIRED')), 
	FOREIGN KEY(supplier_id) REFERENCES suppliers (supplier_id)
)

;
CREATE INDEX ix_contracts_supplier_id ON contracts (supplier_id);

CREATE TABLE demand_records (
	demand_id VARCHAR NOT NULL, 
	sku_id VARCHAR NOT NULL, 
	warehouse_id VARCHAR NOT NULL, 
	demand_date DATE NOT NULL, 
	quantity INTEGER NOT NULL, 
	demand_type VARCHAR NOT NULL, 
	PRIMARY KEY (demand_id), 
	CHECK (quantity>0 AND demand_type IN ('HISTORICAL','PLANNED')), 
	UNIQUE (sku_id, warehouse_id, demand_date, demand_type), 
	FOREIGN KEY(sku_id) REFERENCES products (sku_id), 
	FOREIGN KEY(warehouse_id) REFERENCES warehouses (warehouse_id)
)

;
CREATE INDEX ix_demand_records_sku_id ON demand_records (sku_id);
CREATE INDEX ix_demand_records_warehouse_id ON demand_records (warehouse_id);

CREATE TABLE event_outbox (
	event_id VARCHAR NOT NULL, 
	payload JSONB NOT NULL, 
	status VARCHAR NOT NULL, 
	PRIMARY KEY (event_id), 
	CHECK (status IN ('PENDING','PUBLISHED')), 
	FOREIGN KEY(event_id) REFERENCES business_events (event_id)
)

;
CREATE INDEX ix_event_outbox_event_id ON event_outbox (event_id);

CREATE TABLE inventory_ledger (
	ledger_id VARCHAR NOT NULL, 
	sku_id VARCHAR NOT NULL, 
	warehouse_id VARCHAR NOT NULL, 
	quantity_delta INTEGER NOT NULL, 
	movement_type VARCHAR NOT NULL, 
	source_reference VARCHAR NOT NULL, 
	event_id VARCHAR NOT NULL, 
	occurred_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (ledger_id), 
	CHECK (quantity_delta<>0 AND movement_type IN ('OPENING','RECEIPT','FULFILMENT','ADJUSTMENT','ASSEMBLY_CONSUMPTION','ASSEMBLY_PRODUCTION')), 
	UNIQUE (event_id), 
	FOREIGN KEY(sku_id) REFERENCES products (sku_id), 
	FOREIGN KEY(warehouse_id) REFERENCES warehouses (warehouse_id), 
	FOREIGN KEY(event_id) REFERENCES business_events (event_id)
)

;
CREATE INDEX ix_inventory_ledger_event_id ON inventory_ledger (event_id);
CREATE INDEX ix_inventory_ledger_sku_id ON inventory_ledger (sku_id);
CREATE INDEX ix_inventory_ledger_warehouse_id ON inventory_ledger (warehouse_id);
CREATE INDEX ix_ledger_position_time ON inventory_ledger (sku_id, warehouse_id, occurred_at);

CREATE TABLE inventory_policies (
	sku_id VARCHAR NOT NULL, 
	warehouse_id VARCHAR NOT NULL, 
	safety_stock INTEGER NOT NULL, 
	reorder_point INTEGER NOT NULL, 
	PRIMARY KEY (sku_id, warehouse_id), 
	CHECK (reorder_point>=safety_stock AND safety_stock>=0), 
	FOREIGN KEY(sku_id) REFERENCES products (sku_id), 
	FOREIGN KEY(warehouse_id) REFERENCES warehouses (warehouse_id)
)

;
CREATE INDEX ix_inventory_policies_sku_id ON inventory_policies (sku_id);
CREATE INDEX ix_inventory_policies_warehouse_id ON inventory_policies (warehouse_id);

CREATE TABLE inventory_reservations (
	reservation_id VARCHAR NOT NULL, 
	sku_id VARCHAR NOT NULL, 
	warehouse_id VARCHAR NOT NULL, 
	quantity INTEGER NOT NULL, 
	status VARCHAR NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (reservation_id), 
	CHECK (quantity>0 AND status IN ('ACTIVE','RELEASED','FULFILLED')), 
	FOREIGN KEY(sku_id) REFERENCES products (sku_id), 
	FOREIGN KEY(warehouse_id) REFERENCES warehouses (warehouse_id)
)

;
CREATE INDEX ix_inventory_reservations_sku_id ON inventory_reservations (sku_id);
CREATE INDEX ix_inventory_reservations_warehouse_id ON inventory_reservations (warehouse_id);

CREATE TABLE inventory_snapshots (
	snapshot_id VARCHAR NOT NULL, 
	sku_id VARCHAR NOT NULL, 
	warehouse_id VARCHAR NOT NULL, 
	on_hand INTEGER NOT NULL, 
	reserved INTEGER NOT NULL, 
	as_of TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (snapshot_id), 
	CHECK (on_hand>=reserved AND reserved>=0), 
	UNIQUE (sku_id, warehouse_id, as_of), 
	FOREIGN KEY(sku_id) REFERENCES products (sku_id), 
	FOREIGN KEY(warehouse_id) REFERENCES warehouses (warehouse_id)
)

;
CREATE INDEX ix_inventory_snapshots_sku_id ON inventory_snapshots (sku_id);
CREATE INDEX ix_inventory_snapshots_warehouse_id ON inventory_snapshots (warehouse_id);

CREATE TABLE invoices (
	invoice_id VARCHAR NOT NULL, 
	supplier_id VARCHAR NOT NULL, 
	invoice_number VARCHAR NOT NULL, 
	invoice_date DATE NOT NULL, 
	currency VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (invoice_id), 
	CHECK (currency='INR' AND status IN ('SUBMITTED','APPROVED','DISPUTED')), 
	UNIQUE (supplier_id, invoice_number), 
	FOREIGN KEY(supplier_id) REFERENCES suppliers (supplier_id)
)

;
CREATE INDEX ix_invoices_supplier_id ON invoices (supplier_id);

CREATE TABLE projection_sync_state (
	projection VARCHAR NOT NULL, 
	last_event_id VARCHAR NOT NULL, 
	synchronized_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (projection), 
	FOREIGN KEY(last_event_id) REFERENCES business_events (event_id)
)

;
CREATE INDEX ix_projection_sync_state_last_event_id ON projection_sync_state (last_event_id);

CREATE TABLE purchase_orders (
	po_id VARCHAR NOT NULL, 
	supplier_id VARCHAR NOT NULL, 
	order_date DATE NOT NULL, 
	currency VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (po_id), 
	CHECK (currency='INR' AND status IN ('OPEN','PARTIAL','CLOSED')), 
	FOREIGN KEY(supplier_id) REFERENCES suppliers (supplier_id)
)

;
CREATE INDEX ix_purchase_orders_supplier_id ON purchase_orders (supplier_id);

CREATE TABLE supplier_products (
	supplier_id VARCHAR NOT NULL, 
	sku_id VARCHAR NOT NULL, 
	approved BOOLEAN NOT NULL, 
	unit_cost NUMERIC(14, 2) NOT NULL, 
	currency VARCHAR NOT NULL, 
	lead_time_days INTEGER NOT NULL, 
	minimum_order_quantity INTEGER NOT NULL, 
	available_capacity INTEGER NOT NULL, 
	capacity_period VARCHAR NOT NULL, 
	valid_from DATE NOT NULL, 
	valid_until DATE NOT NULL, 
	PRIMARY KEY (supplier_id, sku_id), 
	CHECK (unit_cost>=0 AND currency='INR' AND lead_time_days>0 AND minimum_order_quantity>0 AND available_capacity>=0 AND valid_until>=valid_from), 
	FOREIGN KEY(supplier_id) REFERENCES suppliers (supplier_id), 
	FOREIGN KEY(sku_id) REFERENCES products (sku_id)
)

;
CREATE INDEX ix_supplier_products_sku_id ON supplier_products (sku_id);
CREATE INDEX ix_supplier_products_supplier_id ON supplier_products (supplier_id);

CREATE TABLE purchase_order_lines (
	po_line_id VARCHAR NOT NULL, 
	po_id VARCHAR NOT NULL, 
	sku_id VARCHAR NOT NULL, 
	warehouse_id VARCHAR NOT NULL, 
	ordered_qty INTEGER NOT NULL, 
	unit_price NUMERIC(14, 2) NOT NULL, 
	due_date DATE NOT NULL, 
	status VARCHAR NOT NULL, 
	PRIMARY KEY (po_line_id), 
	CHECK (ordered_qty>0 AND unit_price>=0 AND status IN ('OPEN','PARTIAL','RECEIVED')), 
	FOREIGN KEY(po_id) REFERENCES purchase_orders (po_id), 
	FOREIGN KEY(sku_id) REFERENCES products (sku_id), 
	FOREIGN KEY(warehouse_id) REFERENCES warehouses (warehouse_id)
)

;
CREATE INDEX ix_purchase_order_lines_po_id ON purchase_order_lines (po_id);
CREATE INDEX ix_purchase_order_lines_sku_id ON purchase_order_lines (sku_id);
CREATE INDEX ix_purchase_order_lines_warehouse_id ON purchase_order_lines (warehouse_id);

CREATE TABLE invoice_lines (
	invoice_line_id VARCHAR NOT NULL, 
	invoice_id VARCHAR NOT NULL, 
	po_line_id VARCHAR NOT NULL, 
	invoiced_qty INTEGER NOT NULL, 
	unit_price NUMERIC(14, 2) NOT NULL, 
	tax_amount NUMERIC(14, 2) NOT NULL, 
	PRIMARY KEY (invoice_line_id), 
	CHECK (invoiced_qty>0 AND unit_price>=0 AND tax_amount>=0), 
	FOREIGN KEY(invoice_id) REFERENCES invoices (invoice_id), 
	FOREIGN KEY(po_line_id) REFERENCES purchase_order_lines (po_line_id)
)

;
CREATE INDEX ix_invoice_lines_invoice_id ON invoice_lines (invoice_id);
CREATE INDEX ix_invoice_lines_po_line_id ON invoice_lines (po_line_id);

CREATE TABLE shipments (
	shipment_id VARCHAR NOT NULL, 
	po_line_id VARCHAR NOT NULL, 
	shipped_qty INTEGER NOT NULL, 
	dispatch_date DATE NOT NULL, 
	original_eta DATE NOT NULL, 
	current_eta DATE NOT NULL, 
	status VARCHAR NOT NULL, 
	PRIMARY KEY (shipment_id), 
	CHECK (shipped_qty>0 AND dispatch_date<=original_eta AND dispatch_date<=current_eta AND status IN ('IN_TRANSIT','PARTIAL','DELIVERED')), 
	FOREIGN KEY(po_line_id) REFERENCES purchase_order_lines (po_line_id)
)

;
CREATE INDEX ix_shipments_po_line_id ON shipments (po_line_id);

CREATE TABLE goods_receipts (
	receipt_id VARCHAR NOT NULL, 
	shipment_id VARCHAR NOT NULL, 
	po_line_id VARCHAR NOT NULL, 
	received_qty INTEGER NOT NULL, 
	received_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	status VARCHAR NOT NULL, 
	PRIMARY KEY (receipt_id), 
	CHECK (received_qty>0 AND status='POSTED'), 
	FOREIGN KEY(shipment_id) REFERENCES shipments (shipment_id), 
	FOREIGN KEY(po_line_id) REFERENCES purchase_order_lines (po_line_id)
)

;
CREATE INDEX ix_goods_receipts_po_line_id ON goods_receipts (po_line_id);
CREATE INDEX ix_goods_receipts_shipment_id ON goods_receipts (shipment_id)""")


def downgrade():
    op.drop_table("goods_receipts")
    op.drop_table("shipments")
    op.drop_table("invoice_lines")
    op.drop_table("purchase_order_lines")
    op.drop_table("supplier_products")
    op.drop_table("purchase_orders")
    op.drop_table("projection_sync_state")
    op.drop_table("invoices")
    op.drop_table("inventory_snapshots")
    op.drop_table("inventory_reservations")
    op.drop_table("inventory_policies")
    op.drop_table("inventory_ledger")
    op.drop_table("event_outbox")
    op.drop_table("demand_records")
    op.drop_table("contracts")
    op.drop_table("bill_of_materials")
    op.drop_table("warehouses")
    op.drop_table("suppliers")
    op.drop_table("products")
    op.drop_table("documents")
    op.drop_table("dataset_manifests")
    op.drop_table("business_events")
