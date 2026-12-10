# Database schema

PostgreSQL stores the following canonical relations. Edges represent declared foreign keys. The generator also checks receipt-to-line consistency, invoice supplier matching and assembly direction inside its transaction.

```mermaid
erDiagram
  warehouses {
    text warehouse_id PK
    text name
    text location
    text status
  }
  suppliers {
    text supplier_id PK
    text name
    text region
    text contact_email
    text status
    text procurement_category
    date onboarded_at
    timestamptz created_at
    text source_type
  }
  products {
    text sku_id PK
    text name
    text category
    text product_type
    text description
    text unit_of_measure
    timestamptz created_at
  }
  supplier_products {
    text supplier_id PK
    text sku_id PK
    boolean approved
    numeric unit_cost
    text currency
    integer lead_time_days
    integer minimum_order_quantity
    integer available_capacity
    text capacity_period
    date valid_from
    date valid_until
  }
  suppliers ||--o{ supplier_products : "supplier_id"
  products ||--o{ supplier_products : "sku_id"
  bill_of_materials {
    text parent_sku PK
    text component_sku PK
    integer quantity_per_unit
  }
  products ||--o{ bill_of_materials : "parent_sku"
  products ||--o{ bill_of_materials : "component_sku"
  inventory_policies {
    text sku_id PK
    text warehouse_id PK
    integer safety_stock
    integer reorder_point
  }
  products ||--o{ inventory_policies : "sku_id"
  warehouses ||--o{ inventory_policies : "warehouse_id"
  contracts {
    text contract_id PK
    integer version PK
    text supplier_id
    date valid_from
    date valid_until
    text status
    text delivery_terms
    text payment_terms
    text penalty_terms
  }
  suppliers ||--o{ contracts : "supplier_id"
  purchase_orders {
    text po_id PK
    text supplier_id
    date order_date
    text currency
    text status
    timestamptz created_at
  }
  suppliers ||--o{ purchase_orders : "supplier_id"
  purchase_order_lines {
    text po_line_id PK
    text po_id
    text sku_id
    text warehouse_id
    integer ordered_qty
    numeric unit_price
    date due_date
    text status
  }
  purchase_orders ||--o{ purchase_order_lines : "po_id"
  products ||--o{ purchase_order_lines : "sku_id"
  warehouses ||--o{ purchase_order_lines : "warehouse_id"
  shipments {
    text shipment_id PK
    text po_line_id
    integer shipped_qty
    date dispatch_date
    date original_eta
    date current_eta
    text status
  }
  purchase_order_lines ||--o{ shipments : "po_line_id"
  goods_receipts {
    text receipt_id PK
    text shipment_id
    text po_line_id
    integer received_qty
    timestamptz received_at
    text status
  }
  shipments ||--o{ goods_receipts : "shipment_id"
  purchase_order_lines ||--o{ goods_receipts : "po_line_id"
  business_events {
    text event_id PK
    text event_type
    text source_reference
    timestamptz occurred_at
  }
  inventory_ledger {
    text ledger_id PK
    text sku_id
    text warehouse_id
    integer quantity_delta
    text movement_type
    text source_reference
    text event_id
    timestamptz occurred_at
  }
  products ||--o{ inventory_ledger : "sku_id"
  warehouses ||--o{ inventory_ledger : "warehouse_id"
  business_events ||--o{ inventory_ledger : "event_id"
  inventory_reservations {
    text reservation_id PK
    text sku_id
    text warehouse_id
    integer quantity
    text status
    timestamptz created_at
  }
  products ||--o{ inventory_reservations : "sku_id"
  warehouses ||--o{ inventory_reservations : "warehouse_id"
  demand_records {
    text demand_id PK
    text sku_id
    text warehouse_id
    date demand_date
    integer quantity
    text demand_type
  }
  products ||--o{ demand_records : "sku_id"
  warehouses ||--o{ demand_records : "warehouse_id"
  inventory_snapshots {
    text snapshot_id PK
    text sku_id
    text warehouse_id
    integer on_hand
    integer reserved
    timestamptz as_of
  }
  products ||--o{ inventory_snapshots : "sku_id"
  warehouses ||--o{ inventory_snapshots : "warehouse_id"
  invoices {
    text invoice_id PK
    text supplier_id
    text invoice_number
    date invoice_date
    text currency
    text status
    timestamptz created_at
  }
  suppliers ||--o{ invoices : "supplier_id"
  invoice_lines {
    text invoice_line_id PK
    text invoice_id
    text po_line_id
    integer invoiced_qty
    numeric unit_price
    numeric tax_amount
  }
  invoices ||--o{ invoice_lines : "invoice_id"
  purchase_order_lines ||--o{ invoice_lines : "po_line_id"
  documents {
    text document_id PK
    text document_type
    text related_entity_id
    text storage_uri
    text checksum
    integer version
    text access_scope
    text source_type
    timestamptz created_at
  }
  event_outbox {
    text event_id PK
    jsonb payload
    text status
  }
  business_events ||--o{ event_outbox : "event_id"
  projection_sync_state {
    text projection PK
    text last_event_id
    timestamptz synchronized_at
  }
  business_events ||--o{ projection_sync_state : "last_event_id"
  dataset_manifests {
    text dataset_version PK
    text generator_version
    integer random_seed
    date reference_date
    text source_type
    jsonb configuration
    jsonb record_counts
    text checksum
    jsonb validation
    jsonb scenarios
  }
```
