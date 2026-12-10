# Canonical data dictionary

All prices and taxes use INR with two decimal places. Quantities use the catalogue unit of measure. Operational dates are local business dates. Timestamp columns store timezone-aware instants. Asterisks below mark primary-key columns.

## warehouses

Distribution sites and their operating locations. `warehouse_id*`, `name`, `location`, `status`.

## suppliers

Fictional supplier identities, synthetic contact addresses and onboarding history. `supplier_id*`, `name`, `region`, `contact_email`, `status`, `procurement_category`, `onboarded_at`, `created_at`, `source_type`.

## products

Stock catalogue including finished goods and components. `sku_id*`, `name`, `category`, `product_type`, `description`, `unit_of_measure`, `created_at`.

## supplier_products

Approved sourcing, INR purchase price, lead time, order minimum and capacity per period. `supplier_id*`, `sku_id*`, `approved`, `unit_cost`, `currency`, `lead_time_days`, `minimum_order_quantity`, `available_capacity`, `capacity_period`, `valid_from`, `valid_until`.

## bill_of_materials

Quantities of components consumed per unit of an assembled finished product. `parent_sku*`, `component_sku*`, `quantity_per_unit`.

## inventory_policies

Stock thresholds per SKU and location. `sku_id*`, `warehouse_id*`, `safety_stock`, `reorder_point`.

## contracts

Versioned supplier agreements with explicit validity and delivery remedies. `contract_id*`, `version*`, `supplier_id`, `valid_from`, `valid_until`, `status`, `delivery_terms`, `payment_terms`, `penalty_terms`.

## purchase_orders

Supplier orders in INR, dated on the business calendar. `po_id*`, `supplier_id`, `order_date`, `currency`, `status`, `created_at`.

## purchase_order_lines

Ordered quantities, negotiated unit prices and receiving locations. `po_line_id*`, `po_id`, `sku_id`, `warehouse_id`, `ordered_qty`, `unit_price`, `due_date`, `status`.

## shipments

Dispatches with original and current arrival schedules. `shipment_id*`, `po_line_id`, `shipped_qty`, `dispatch_date`, `original_eta`, `current_eta`, `status`.

## goods_receipts

Posted quantities by shipment and order line. `receipt_id*`, `shipment_id`, `po_line_id`, `received_qty`, `received_at`, `status`.

## business_events

Immutable movement event identities and timestamps. `event_id*`, `event_type`, `source_reference`, `occurred_at`.

## inventory_ledger

Signed movements that determine physical inventory. `ledger_id*`, `sku_id`, `warehouse_id`, `quantity_delta`, `movement_type`, `source_reference`, `event_id`, `occurred_at`.

## inventory_reservations

Stock committed to customers, held while active. `reservation_id*`, `sku_id`, `warehouse_id`, `quantity`, `status`, `created_at`.

## demand_records

Daily fulfilled historical demand and future unreserved requirements. `demand_id*`, `sku_id`, `warehouse_id`, `demand_date`, `quantity`, `demand_type`.

## inventory_snapshots

Closing physical and reserved quantities at the baseline timestamp. `snapshot_id*`, `sku_id`, `warehouse_id`, `on_hand`, `reserved`, `as_of`.

## invoices

Supplier invoice headers, with supplier-scoped invoice numbers. `invoice_id*`, `supplier_id`, `invoice_number`, `invoice_date`, `currency`, `status`, `created_at`.

## invoice_lines

Billed quantities and tax against individual order lines. `invoice_line_id*`, `invoice_id`, `po_line_id`, `invoiced_qty`, `unit_price`, `tax_amount`.

## documents

Document references reserved for future ingestion. `document_id*`, `document_type`, `related_entity_id`, `storage_uri`, `checksum`, `version`, `access_scope`, `source_type`, `created_at`.

## event_outbox

Unpublished events reserved for future worker processing. `event_id*`, `payload`, `status`.

## projection_sync_state

Last event applied to each derived representation. `projection*`, `last_event_id`, `synchronized_at`.

## dataset_manifests

Synthetic provenance, reproducibility settings, checksum and validation outcomes. `dataset_version*`, `generator_version`, `random_seed`, `reference_date`, `source_type`, `configuration`, `record_counts`, `checksum`, `validation`, `scenarios`.
