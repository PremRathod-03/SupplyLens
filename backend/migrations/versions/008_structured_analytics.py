"""Create explicit read-only analytical projections for structured retrieval."""

from alembic import op

revision = "008_structured_analytics"
down_revision = "007_embedding_configuration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS analytics")
    op.execute("REVOKE ALL ON SCHEMA analytics FROM PUBLIC")
    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_inventory_position WITH (security_barrier=true) AS
        SELECT p.sku_id, p.name AS product_name, p.category, w.warehouse_id, w.name AS warehouse_name,
            coalesce(l.ledger_on_hand,0)::bigint AS ledger_on_hand,
            coalesce(r.reserved_quantity,0)::bigint AS reserved_quantity,
            (coalesce(l.ledger_on_hand,0)-coalesce(r.reserved_quantity,0))::bigint AS available_quantity,
            ip.safety_stock, ip.reorder_point, snap.on_hand AS snapshot_on_hand,
            snap.reserved AS snapshot_reserved, snap.as_of::date AS snapshot_as_of,
            CASE WHEN snap.on_hand IS NULL THEN NULL ELSE snap.on_hand-coalesce(l.ledger_on_hand,0) END AS snapshot_on_hand_delta,
            CASE WHEN snap.reserved IS NULL THEN NULL ELSE snap.reserved-coalesce(r.reserved_quantity,0) END AS snapshot_reserved_delta,
            clock.effective_business_date
        FROM products p
        JOIN inventory_policies ip ON ip.sku_id=p.sku_id
        JOIN warehouses w ON w.warehouse_id=ip.warehouse_id
        CROSS JOIN LATERAL (SELECT coalesce(max(reference_date),current_date) effective_business_date FROM dataset_manifests) clock
        LEFT JOIN LATERAL (
            SELECT sum(quantity_delta) ledger_on_hand FROM inventory_ledger il
            WHERE il.sku_id=p.sku_id AND il.warehouse_id=w.warehouse_id
              AND il.occurred_at::date<=clock.effective_business_date
        ) l ON true
        LEFT JOIN LATERAL (
            SELECT sum(quantity) reserved_quantity FROM inventory_reservations ir
            WHERE ir.sku_id=p.sku_id AND ir.warehouse_id=w.warehouse_id AND ir.status='ACTIVE'
              AND ir.created_at::date<=clock.effective_business_date
        ) r ON true
        LEFT JOIN LATERAL (
            SELECT on_hand,reserved,as_of FROM inventory_snapshots sn
            WHERE sn.sku_id=p.sku_id AND sn.warehouse_id=w.warehouse_id
              AND sn.as_of::date<=clock.effective_business_date
            ORDER BY sn.as_of DESC LIMIT 1
        ) snap ON true
    """)
    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_supplier_performance WITH (security_barrier=true) AS
        SELECT s.supplier_id,s.name AS supplier_name,s.status AS supplier_status,
            po.po_id AS purchase_order_id,l.po_line_id AS purchase_order_line_id,
            po.order_date,l.due_date,l.ordered_qty AS ordered_quantity,
            coalesce(rt.received_quantity,0)::bigint AS received_quantity,
            completed.completion_date,
            CASE WHEN completed.completion_date IS NULL THEN NULL
                 ELSE completed.completion_date-po.order_date END AS lead_time_days,
            CASE WHEN completed.completion_date IS NULL THEN NULL
                 ELSE completed.completion_date<=l.due_date END AS on_time
        FROM suppliers s
        JOIN purchase_orders po ON po.supplier_id=s.supplier_id
        JOIN purchase_order_lines l ON l.po_id=po.po_id
        LEFT JOIN LATERAL (
            SELECT sum(received_qty) received_quantity FROM goods_receipts gr
            WHERE gr.po_line_id=l.po_line_id
        ) rt ON true
        LEFT JOIN LATERAL (
            SELECT received_at::date AS completion_date FROM (
                SELECT gr.receipt_id,gr.received_at, sum(gr.received_qty) OVER (ORDER BY gr.received_at,gr.receipt_id) cumulative
                FROM goods_receipts gr WHERE gr.po_line_id=l.po_line_id
            ) ordered_receipts WHERE cumulative>=l.ordered_qty
            ORDER BY received_at,receipt_id LIMIT 1
        ) completed ON true
    """)
    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_purchase_order_lines WITH (security_barrier=true) AS
        SELECT po.po_id AS purchase_order_id,po.supplier_id,s.name AS supplier_name,po.order_date,
            po.status AS order_status,l.po_line_id AS purchase_order_line_id,l.sku_id,p.name AS product_name,
            p.category,l.warehouse_id,l.ordered_qty AS ordered_quantity,l.unit_price,po.currency,l.due_date,
            l.status AS line_status,coalesce(rt.received_quantity,0)::bigint AS received_quantity,
            greatest(l.ordered_qty-coalesce(rt.received_quantity,0),0)::bigint AS outstanding_quantity,
            (l.ordered_qty*l.unit_price)::numeric(20,2) AS ordered_line_value
        FROM purchase_orders po JOIN suppliers s ON s.supplier_id=po.supplier_id
        JOIN purchase_order_lines l ON l.po_id=po.po_id JOIN products p ON p.sku_id=l.sku_id
        LEFT JOIN LATERAL (SELECT sum(received_qty) received_quantity FROM goods_receipts gr
            WHERE gr.po_line_id=l.po_line_id) rt ON true
    """)
    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_shipment_status WITH (security_barrier=true) AS
        SELECT sh.shipment_id,po.po_id AS purchase_order_id,l.po_line_id AS purchase_order_line_id,
            po.supplier_id,l.sku_id,l.warehouse_id,sh.shipped_qty AS shipped_quantity,
            coalesce(rt.received_quantity,0)::bigint AS received_quantity,
            greatest(sh.shipped_qty-coalesce(rt.received_quantity,0),0)::bigint AS outstanding_quantity,
            sh.dispatch_date,sh.original_eta,sh.current_eta,sh.status
        FROM shipments sh JOIN purchase_order_lines l ON l.po_line_id=sh.po_line_id
        JOIN purchase_orders po ON po.po_id=l.po_id
        LEFT JOIN LATERAL (SELECT sum(received_qty) received_quantity FROM goods_receipts gr
            WHERE gr.shipment_id=sh.shipment_id) rt ON true
    """)
    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_procurement_expenditure WITH (security_barrier=true) AS
        SELECT po.po_id AS purchase_order_id,po.supplier_id,s.name AS supplier_name,po.order_date,
            po.status AS order_status,l.po_line_id AS purchase_order_line_id,l.sku_id,p.name AS product_name,
            p.category,l.warehouse_id,l.ordered_qty AS ordered_quantity,l.unit_price,po.currency,
            (l.ordered_qty*l.unit_price)::numeric(20,2) AS ordered_value
        FROM purchase_orders po JOIN suppliers s ON s.supplier_id=po.supplier_id
        JOIN purchase_order_lines l ON l.po_id=po.po_id JOIN products p ON p.sku_id=l.sku_id
        WHERE po.status<>'CANCELLED'
    """)
    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_invoice_matching WITH (security_barrier=true) AS
        SELECT i.invoice_id,i.invoice_number,i.invoice_date,i.status AS invoice_status,i.supplier_id,
            il.invoice_line_id,l.po_id AS purchase_order_id,l.po_line_id AS purchase_order_line_id,
            l.sku_id,l.warehouse_id,l.ordered_qty AS ordered_quantity,
            coalesce(rt.received_quantity,0)::bigint AS received_quantity,il.invoiced_qty AS invoiced_quantity,
            l.unit_price AS order_unit_price,il.unit_price AS invoice_unit_price,
            (il.unit_price-l.unit_price)::numeric(16,2) AS price_delta,
            (il.invoiced_qty-coalesce(rt.received_quantity,0))::bigint AS quantity_delta,
            array_remove(ARRAY[
                CASE WHEN i.supplier_id<>po.supplier_id THEN 'SUPPLIER_MISMATCH' END,
                CASE WHEN il.unit_price<>l.unit_price THEN 'PRICE_MISMATCH' END,
                CASE WHEN il.invoiced_qty>coalesce(rt.received_quantity,0) THEN 'QUANTITY_MISMATCH' END,
                CASE WHEN coalesce(rt.received_quantity,0)=0 THEN 'PENDING_RECEIPT' END
            ],NULL)::text[] AS matching_reason
        FROM invoices i JOIN invoice_lines il ON il.invoice_id=i.invoice_id
        JOIN purchase_order_lines l ON l.po_line_id=il.po_line_id
        JOIN purchase_orders po ON po.po_id=l.po_id
        LEFT JOIN LATERAL (SELECT sum(received_qty) received_quantity FROM goods_receipts gr
            WHERE gr.po_line_id=l.po_line_id) rt ON true
    """)
    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_approved_supplier_products WITH (security_barrier=true) AS
        SELECT sp.supplier_id,s.name AS supplier_name,s.status AS supplier_status,sp.sku_id,p.name AS product_name,
            sp.approved,sp.unit_cost,sp.currency,sp.lead_time_days,sp.minimum_order_quantity,
            sp.available_capacity,sp.capacity_period,sp.valid_from AS relationship_valid_from,
            sp.valid_until AS relationship_valid_until,c.contract_id,c.version AS contract_version,
            c.status AS contract_status,c.valid_from AS contract_valid_from,c.valid_until AS contract_valid_until
        FROM supplier_products sp JOIN suppliers s ON s.supplier_id=sp.supplier_id
        JOIN products p ON p.sku_id=sp.sku_id
        LEFT JOIN LATERAL (SELECT contract_id,version,status,valid_from,valid_until FROM contracts c0
            WHERE c0.supplier_id=sp.supplier_id ORDER BY c0.version DESC LIMIT 1) c ON true
        WHERE sp.approved
    """)
    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_risk_projection_details WITH (security_barrier=true) AS
        SELECT r.risk_id,r.supplier_id,r.sku_id,r.warehouse_id,r.score,r.severity,r.conditions,
            r.operational_version,r.status AS risk_status,r.effective_business_date,
            r.first_shortage_date,r.last_evaluated_at,coalesce(current_state.version,0) AS current_operational_version,
            CASE WHEN current_state.version IS NULL OR r.operational_version<current_state.version THEN 'STALE'
                 ELSE 'FRESH' END AS freshness_state
        FROM risk_alerts r
        LEFT JOIN LATERAL (SELECT max(version) version FROM operational_state WHERE status='CURRENT') current_state ON true
    """)


def downgrade() -> None:
    for view in (
        "v_risk_projection_details", "v_approved_supplier_products", "v_invoice_matching",
        "v_procurement_expenditure", "v_shipment_status", "v_purchase_order_lines",
        "v_supplier_performance", "v_inventory_position",
    ):
        op.execute(f"DROP VIEW IF EXISTS analytics.{view}")
    op.execute("DROP SCHEMA IF EXISTS analytics")
