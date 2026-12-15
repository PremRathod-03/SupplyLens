"""Predefined, parameterized structured retrieval over canonical records."""

import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from time import perf_counter
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.domain.freshness import classify_freshness
from app.domain.inventory import project_inventory
from app.domain.invoice_matching import match_invoices
from app.domain.risk_engine import score_risk
from app.domain.supplier_metrics import calculate_supplier_metrics
from app.domain.supplier_ranking import rank_suppliers
from app.structured_retrieval.registry import TOOL_REGISTRY
from app.structured_retrieval.schemas import (
    AlternativeSuppliersInput,
    InventoryInput,
    InvoiceDiscrepancyInput,
    ProcurementSpendInput,
    ProjectionInput,
    PurchaseOrdersInput,
    RetrievalState,
    RiskDetailsInput,
    ShipmentsInput,
    StructuredEvidence,
    SupplierPerformanceInput,
)


def _rows(db: Connection, statement: str, params: dict | None = None) -> list[dict]:
    return [dict(row) for row in db.execute(text(statement), params or {}).mappings().all()]


def _dataset_version(db: Connection) -> str | None:
    return db.execute(text("SELECT max(dataset_version) FROM dataset_manifests")).scalar_one_or_none()


def _operational_version(db: Connection) -> int | None:
    value = db.execute(text("SELECT max(version) FROM operational_state WHERE status='CURRENT'")).scalar_one_or_none()
    return int(value) if value is not None else None


def _evidence(
    db: Connection,
    *,
    tool_name: str,
    values: dict[str, Any],
    source_ids: list[str],
    entity_ids: dict[str, list[str]],
    effective_date: date,
    freshness: str = "FRESH",
    units: dict[str, str] | None = None,
    currency: str | None = None,
    assumptions: list[str] | None = None,
    limitations: list[str] | None = None,
) -> StructuredEvidence:
    stable_payload = json.dumps(
        {"tool": tool_name, "sources": sorted(source_ids), "values": values,
         "date": effective_date.isoformat(), "scope": "LOCAL_DEMO"},
        sort_keys=True, default=str, separators=(",", ":"),
    )
    evidence_id = "SQL-" + sha256(stable_payload.encode()).hexdigest()[:24]
    return StructuredEvidence(
        evidence_id=evidence_id,
        executed_tool=tool_name,
        source_record_ids=sorted(set(source_ids)),
        related_entity_ids=entity_ids,
        structured_values=values,
        units=units or {},
        currency=currency,
        effective_business_date=effective_date,
        retrieved_at=datetime.now(timezone.utc),
        dataset_version=_dataset_version(db),
        operational_snapshot_version=_operational_version(db),
        freshness_state=freshness,
        assumptions=assumptions or [],
        limitations=limitations or [],
    )


def _inventory_position(db: Connection, sku_id: str, warehouse_id: str, as_of: date) -> dict | None:
    row = db.execute(text("""
        SELECT p.sku_id, p.name product_name, w.warehouse_id,
               coalesce(l.ledger_on_hand, 0)::bigint ledger_on_hand,
               coalesce(r.reserved, 0)::bigint reserved,
               ip.safety_stock, ip.reorder_point,
               snap.snapshot_id, snap.on_hand snapshot_on_hand,
               snap.reserved snapshot_reserved, snap.as_of snapshot_as_of,
               coalesce(l.refs, ARRAY[]::text[]) ledger_refs,
               coalesce(r.refs, ARRAY[]::text[]) reservation_refs
        FROM products p CROSS JOIN warehouses w
        JOIN inventory_policies ip ON ip.sku_id=p.sku_id AND ip.warehouse_id=w.warehouse_id
        LEFT JOIN LATERAL (
          SELECT sum(quantity_delta) ledger_on_hand,
                 array_agg(ledger_id ORDER BY occurred_at, ledger_id) refs
          FROM inventory_ledger WHERE sku_id=p.sku_id AND warehouse_id=w.warehouse_id
            AND occurred_at::date <= :as_of
        ) l ON true
        LEFT JOIN LATERAL (
          SELECT sum(quantity) reserved, array_agg(reservation_id ORDER BY reservation_id) refs
          FROM inventory_reservations WHERE sku_id=p.sku_id AND warehouse_id=w.warehouse_id
            AND status='ACTIVE' AND created_at::date <= :as_of
        ) r ON true
        LEFT JOIN LATERAL (
          SELECT snapshot_id, on_hand, reserved, as_of FROM inventory_snapshots
          WHERE sku_id=p.sku_id AND warehouse_id=w.warehouse_id AND as_of::date <= :as_of
          ORDER BY as_of DESC LIMIT 1
        ) snap ON true
        WHERE p.sku_id=:sku AND w.warehouse_id=:warehouse
    """), {"sku": sku_id, "warehouse": warehouse_id, "as_of": as_of}).mappings().one_or_none()
    if row is None:
        return None
    result = dict(row)
    result["available"] = int(result["ledger_on_hand"]) - int(result["reserved"])
    result["snapshot_on_hand_delta"] = (
        int(result["snapshot_on_hand"]) - int(result["ledger_on_hand"])
        if result["snapshot_on_hand"] is not None else None
    )
    result["snapshot_reserved_delta"] = (
        int(result["snapshot_reserved"]) - int(result["reserved"])
        if result["snapshot_reserved"] is not None else None
    )
    result["freshness_state"] = (
        "STALE_SOURCE" if result["snapshot_on_hand_delta"] not in (None, 0)
        or result["snapshot_reserved_delta"] not in (None, 0) else "FRESH"
    )
    return result


def execute_tool(db: Connection, tool_name: str, raw_parameters: dict, *, effective_date: date) -> dict:
    """Validate a registered input and execute one deterministic business tool."""
    started = perf_counter()
    definition = TOOL_REGISTRY.get(tool_name)
    if definition is None:
        return {"state": RetrievalState.REJECTED_QUERY, "items": [], "evidence": [], "warnings": [], "error_classification": "UNKNOWN_TOOL", "latency_ms": 0.0}
    params = definition.input_model.model_validate(raw_parameters)
    items: list[dict] = []
    evidence: list[StructuredEvidence] = []
    warnings: list[str] = []
    state = RetrievalState.SUCCESS

    if isinstance(params, InventoryInput) and not isinstance(params, ProjectionInput):
        position = _inventory_position(db, params.sku_id, params.warehouse_id, effective_date)
        if position is not None:
            items = [{k: position[k] for k in (
                "sku_id", "product_name", "warehouse_id", "ledger_on_hand", "reserved", "available",
                "safety_stock", "reorder_point", "snapshot_on_hand", "snapshot_reserved",
                "snapshot_as_of", "snapshot_on_hand_delta", "snapshot_reserved_delta",
            )}]
            source_ids = list(position["ledger_refs"]) + list(position["reservation_refs"])
            if position["snapshot_id"]:
                source_ids.append(str(position["snapshot_id"]))
            evidence.append(_evidence(db, tool_name=tool_name, values=items[0], source_ids=source_ids,
                entity_ids={"PRODUCT": [params.sku_id], "WAREHOUSE": [params.warehouse_id]},
                effective_date=effective_date, freshness=position["freshness_state"],
                units={"ledger_on_hand": "units", "reserved": "units", "available": "units", "safety_stock": "units", "reorder_point": "units"},
                assumptions=["Physical on-hand is the sum of canonical inventory ledger movements through the effective date.", "Only ACTIVE reservations created by the effective date are deducted."],
                limitations=["Snapshot values are shown only as a freshness comparison; they do not override the canonical ledger."]))
            if position["freshness_state"] == "STALE_SOURCE":
                warnings.append("Persisted inventory snapshot disagrees with the canonical ledger or active reservation total.")

    elif isinstance(params, ProjectionInput):
        position = _inventory_position(db, params.sku_id, params.warehouse_id, effective_date)
        if position is not None:
            stop_date = effective_date + timedelta(days=params.horizon)
            demand = _rows(db, """SELECT demand_id,demand_date,quantity FROM demand_records
                WHERE sku_id=:sku AND warehouse_id=:warehouse AND demand_type='PLANNED'
                  AND demand_date>=:start AND demand_date<:stop ORDER BY demand_date,demand_id""",
                {"sku": params.sku_id, "warehouse": params.warehouse_id, "start": effective_date, "stop": stop_date})
            receipts = _rows(db, """SELECT s.current_eta date,
                greatest(s.shipped_qty-coalesce(r.received,0),0) quantity,s.shipment_id reference
                FROM shipments s JOIN purchase_order_lines l USING(po_line_id)
                LEFT JOIN (SELECT shipment_id,sum(received_qty) received FROM goods_receipts GROUP BY shipment_id) r USING(shipment_id)
                WHERE l.sku_id=:sku AND l.warehouse_id=:warehouse AND s.status<>'DELIVERED'
                  AND s.current_eta>=:start AND s.current_eta<:stop AND greatest(s.shipped_qty-coalesce(r.received,0),0)>0
                ORDER BY s.current_eta,s.shipment_id""",
                {"sku": params.sku_id, "warehouse": params.warehouse_id, "start": effective_date, "stop": stop_date})
            projection = project_inventory(start_date=effective_date, available_inventory=position["available"],
                safety_stock=int(position["safety_stock"]), demand=demand, receipts=receipts, horizon=params.horizon)
            covered = {row["demand_date"] for row in demand}
            expected = {effective_date + timedelta(days=offset) for offset in range(params.horizon)}
            missing = sorted(expected - covered)
            day_items = [day.__dict__ for day in projection.days]
            source_ids = list(position["ledger_refs"]) + list(position["reservation_refs"])
            source_ids.extend(str(row["demand_id"]) for row in demand)
            source_ids.extend(str(row["reference"]) for row in receipts)
            items = [{"sku_id": params.sku_id, "warehouse_id": params.warehouse_id,
                "effective_business_date": effective_date, "horizon_days": params.horizon,
                "days": day_items, "first_shortage_date": projection.first_shortage_date,
                "first_safety_stock_breach_date": projection.first_safety_stock_breach_date,
                "maximum_shortage": projection.maximum_shortage, "shortage_days": projection.shortage_days,
                "scheduled_incoming_receipts": receipts, "expected_demand": demand,
                "missing_demand_dates": missing, "completeness": "COMPLETE" if not missing else "INCOMPLETE"}]
            evidence.append(_evidence(db, tool_name=tool_name, values=items[0], source_ids=source_ids,
                entity_ids={"PRODUCT": [params.sku_id], "WAREHOUSE": [params.warehouse_id]},
                effective_date=effective_date, freshness=position["freshness_state"],
                units={"available": "units", "receipt_quantity": "units", "demand_quantity": "units", "shortage_quantity": "units"},
                assumptions=["Planned demand and scheduled non-delivered shipment quantities are projected by the deterministic inventory engine.", "No demand is inferred for dates without planned records."],
                limitations=["Missing demand dates are disclosed and are not interpreted as zero demand."]))
            if missing:
                warnings.append("Demand coverage is incomplete; uncovered dates are not assumed to have zero demand.")
            if position["freshness_state"] == "STALE_SOURCE":
                warnings.append("The persisted snapshot differs from the canonical ledger; the projection starts from ledger-derived availability.")

    elif isinstance(params, SupplierPerformanceInput):
        end = params.end_date or effective_date
        start = params.start_date or end - timedelta(days=90)
        supplier = db.execute(text("SELECT supplier_id,name,status FROM suppliers WHERE supplier_id=:id"), {"id": params.supplier_id}).mappings().one_or_none()
        if supplier is not None:
            orders = _rows(db, "SELECT po_id,supplier_id,order_date,status FROM purchase_orders WHERE supplier_id=:id", {"id": params.supplier_id})
            lines = _rows(db, "SELECT po_line_id,po_id,ordered_qty,due_date,unit_price FROM purchase_order_lines WHERE po_id IN (SELECT po_id FROM purchase_orders WHERE supplier_id=:id)", {"id": params.supplier_id})
            eligible = [line for line in lines if start <= line["due_date"] <= end]
            eligible_line_ids = {line["po_line_id"] for line in eligible}
            eligible_order_ids = {line["po_id"] for line in eligible}
            receipts = _rows(db, """SELECT gr.receipt_id,gr.po_line_id,gr.received_qty,gr.received_at
                FROM goods_receipts gr WHERE gr.po_line_id=ANY(:line_ids) AND gr.received_at::date<=:end
                ORDER BY gr.received_at,gr.receipt_id""",
                {"line_ids": list(eligible_line_ids), "end": end}) if eligible_line_ids else []
            invoices = _rows(db, """SELECT il.invoice_id,il.po_line_id,il.invoiced_qty,il.unit_price
                FROM invoice_lines il JOIN invoices i USING(invoice_id)
                WHERE il.po_line_id=ANY(:line_ids) AND i.invoice_date<=:end
                ORDER BY i.invoice_date,i.invoice_id,il.invoice_line_id""",
                {"line_ids": list(eligible_line_ids), "end": end}) if eligible_line_ids else []
            metrics = calculate_supplier_metrics(params.supplier_id, orders=orders, lines=eligible, receipts=receipts, invoices=invoices, start=start, end=end)
            received_by_line: defaultdict[str, int] = defaultdict(int)
            for receipt in receipts:
                received_by_line[receipt["po_line_id"]] += receipt["received_qty"]
            lines_by_order: dict[str, list[dict]] = defaultdict(list)
            for line in eligible:
                lines_by_order[line["po_id"]].append(line)
            completed_orders = [po_id for po_id, order_lines in lines_by_order.items()
                if order_lines and all(received_by_line[line["po_line_id"]] >= line["ordered_qty"] for line in order_lines)]
            overdue_orders = {line["po_id"] for line in eligible
                if line["due_date"] < end and received_by_line[line["po_line_id"]] < line["ordered_qty"]}
            metrics.update({"supplier_name": supplier["name"], "supplier_status": supplier["status"],
                "eligible_completed_order_count": len(completed_orders),
                "eligible_completed_order_line_count": metrics["otif_denominator"],
                "overdue_incomplete_orders": len(overdue_orders),
                "mean_lead_time_days": metrics["average_lead_time_days"],
                "lead_time_variability_days": metrics["lead_time_stddev_days"] if metrics["otif_denominator"] > 1 else None,
                "period": {"start": start, "end": end}})
            metric_warnings = []
            if not metrics["otif_denominator"]:
                metric_warnings.append("Insufficient completed eligible orders; OTIF and lead-time means are unavailable.")
            elif metrics["otif_denominator"] < 5:
                metric_warnings.append("Fewer than five completed order lines are in the measurement sample.")
            metrics["warnings"] = metric_warnings
            warnings.extend(metric_warnings)
            items = [metrics]
            source_ids = [str(x["po_id"]) for x in orders if x["po_id"] in eligible_order_ids] + [str(x["po_line_id"]) for x in eligible]
            source_ids += [str(x["receipt_id"]) for x in receipts]
            source_ids += [str(x["invoice_id"]) for x in invoices]
            evidence.append(_evidence(db, tool_name=tool_name, values=metrics, source_ids=source_ids,
                entity_ids={"SUPPLIER": [params.supplier_id]}, effective_date=end,
                units={"otif_percent": "percent", "mean_lead_time_days": "days", "lead_time_variability_days": "days"}, currency="INR",
                assumptions=["Eligibility follows the current supplier metrics service and line due-date measurement period."],
                limitations=["No eligible completed lines yields null metrics, not zero."]))

    elif isinstance(params, PurchaseOrdersInput):
        clauses = ["(CAST(:po AS text) IS NULL OR po.po_id=:po)", "(CAST(:line AS text) IS NULL OR l.po_line_id=:line)",
            "(CAST(:supplier AS text) IS NULL OR po.supplier_id=:supplier)", "(CAST(:sku AS text) IS NULL OR l.sku_id=:sku)",
            "(CAST(:warehouse AS text) IS NULL OR l.warehouse_id=:warehouse)", "((CAST(:status AS text) IS NULL AND (CAST(:po AS text) IS NOT NULL OR CAST(:line AS text) IS NOT NULL OR po.status IN ('OPEN','PARTIAL'))) OR po.status=:status)",
            "(CAST(:start AS date) IS NULL OR po.order_date>=:start)", "(CAST(:end AS date) IS NULL OR po.order_date<=:end)"]
        rows = _rows(db, f"""SELECT po.po_id,po.supplier_id,s.name supplier_name,po.order_date,po.status,
            l.po_line_id,l.sku_id,p.name product_name,l.warehouse_id,l.ordered_qty,l.unit_price,
            l.due_date,l.status line_status,coalesce(r.received_qty,0)::bigint received_qty,
            greatest(l.ordered_qty-coalesce(r.received_qty,0),0)::bigint outstanding_qty
            FROM purchase_orders po JOIN purchase_order_lines l USING(po_id)
            JOIN suppliers s USING(supplier_id) JOIN products p USING(sku_id)
            LEFT JOIN (SELECT po_line_id,sum(received_qty) received_qty FROM goods_receipts GROUP BY po_line_id) r USING(po_line_id)
            WHERE {' AND '.join(clauses)} ORDER BY po.order_date DESC,po.po_id,l.po_line_id LIMIT :limit""",
            {"po": params.po_id, "line": params.po_line_id, "supplier": params.supplier_id, "sku": params.sku_id, "warehouse": params.warehouse_id,
             "status": params.status, "start": params.start_date, "end": params.end_date, "limit": params.limit})
        items = rows
        for row in rows:
            evidence.append(_evidence(db, tool_name=tool_name, values=row,
                source_ids=[str(row["po_id"]), str(row["po_line_id"])],
                entity_ids={"SUPPLIER": [str(row["supplier_id"])], "PRODUCT": [str(row["sku_id"])], "WAREHOUSE": [str(row["warehouse_id"])], "PURCHASE_ORDER": [str(row["po_id"])], "PURCHASE_ORDER_LINE": [str(row["po_line_id"])]},
                effective_date=effective_date, units={"ordered_qty": "units", "received_qty": "units", "outstanding_qty": "units", "unit_price": "INR per unit"}, currency="INR",
                assumptions=["Outstanding quantity is ordered quantity less posted receipts, floored at zero."]))

    elif isinstance(params, ShipmentsInput):
        clauses = ["(CAST(:shipment AS text) IS NOT NULL AND s.shipment_id=:shipment) OR (CAST(:shipment AS text) IS NULL AND (s.current_eta>s.original_eta OR (s.status<>'DELIVERED' AND s.current_eta<:as_of)))"]
        rows = _rows(db, f"""SELECT s.shipment_id,s.original_eta,s.current_eta,s.status,s.dispatch_date,
            s.shipped_qty,coalesce(r.received_qty,0)::bigint received_qty,
            greatest(s.shipped_qty-coalesce(r.received_qty,0),0)::bigint outstanding_qty,
            l.po_line_id,po.po_id,po.supplier_id,sup.name supplier_name,l.sku_id,p.name product_name,
            l.warehouse_id,l.ordered_qty,l.unit_price,l.due_date
            FROM shipments s JOIN purchase_order_lines l USING(po_line_id) JOIN purchase_orders po USING(po_id)
            JOIN suppliers sup USING(supplier_id) JOIN products p USING(sku_id)
            LEFT JOIN (SELECT shipment_id,sum(received_qty) received_qty FROM goods_receipts GROUP BY shipment_id) r USING(shipment_id)
            WHERE ({clauses[0]}) AND (CAST(:supplier AS text) IS NULL OR po.supplier_id=:supplier)
              AND (CAST(:sku AS text) IS NULL OR l.sku_id=:sku) AND (CAST(:warehouse AS text) IS NULL OR l.warehouse_id=:warehouse)
              AND (CAST(:start AS date) IS NULL OR s.current_eta>=:start OR s.original_eta>=:start)
              AND (CAST(:end AS date) IS NULL OR s.current_eta<=:end OR s.original_eta<=:end)
            ORDER BY s.current_eta,s.shipment_id LIMIT :limit""",
            {"shipment": params.shipment_id, "as_of": effective_date, "supplier": params.supplier_id,
             "sku": params.sku_id, "warehouse": params.warehouse_id, "start": params.start_date,
             "end": params.end_date, "limit": params.limit})
        items = []
        for row in rows:
            row["delivery_state"] = "DELIVERED" if row["status"] == "DELIVERED" else "DELAYED" if row["current_eta"] > row["original_eta"] else "OVERDUE" if row["current_eta"] < effective_date else "ON_TIME"
            items.append(row)
            evidence.append(_evidence(db, tool_name=tool_name, values=row,
                source_ids=[str(row["shipment_id"]), str(row["po_id"]), str(row["po_line_id"])],
                entity_ids={"SHIPMENT": [str(row["shipment_id"])], "PURCHASE_ORDER": [str(row["po_id"])], "PURCHASE_ORDER_LINE": [str(row["po_line_id"])], "SUPPLIER": [str(row["supplier_id"])], "PRODUCT": [str(row["sku_id"])], "WAREHOUSE": [str(row["warehouse_id"])]},
                effective_date=effective_date, units={"shipped_qty": "units", "received_qty": "units", "outstanding_qty": "units", "unit_price": "INR per unit"}, currency="INR"))

    elif isinstance(params, ProcurementSpendInput):
        rows = _rows(db, """WITH matching AS (
            SELECT po.po_id,po.supplier_id,s.name supplier_name,po.order_date,po.status,
                l.po_line_id,l.sku_id,p.name product_name,p.category,l.warehouse_id,l.ordered_qty,l.unit_price,
                (l.ordered_qty*l.unit_price)::numeric(20,2) ordered_line_value,po.currency,
                sum(l.ordered_qty*l.unit_price) OVER() total_ordered_value,
                sum(l.ordered_qty) OVER() total_ordered_quantity,
                count(*) OVER() total_line_count
            FROM purchase_orders po JOIN suppliers s USING(supplier_id)
            JOIN purchase_order_lines l USING(po_id) JOIN products p USING(sku_id)
            WHERE (CAST(:supplier AS text) IS NULL OR po.supplier_id=:supplier) AND (CAST(:sku AS text) IS NULL OR l.sku_id=:sku)
              AND (CAST(:category AS text) IS NULL OR lower(trim(p.category))=lower(trim(:category)))
              AND (CAST(:warehouse AS text) IS NULL OR l.warehouse_id=:warehouse)
              AND (CAST(:start AS date) IS NULL OR po.order_date>=:start) AND (CAST(:end AS date) IS NULL OR po.order_date<=:end)
              AND po.status<>'CANCELLED'
        ) SELECT * FROM matching ORDER BY order_date,po_id,po_line_id LIMIT :limit""",
            {"supplier": params.supplier_id, "sku": params.sku_id, "category": params.category,
             "warehouse": params.warehouse_id, "start": params.start_date, "end": params.end_date, "limit": params.limit})
        if rows:
            total = Decimal(rows[0]["total_ordered_value"])
            matched_quantity = int(rows[0]["total_ordered_quantity"])
            matched_line_count = int(rows[0]["total_line_count"])
            returned_lines = [{key: value for key, value in row.items() if not key.startswith("total_")} for row in rows]
            limitations = ["This is an order commitment; it does not indicate an invoice or payment."]
            if matched_line_count > len(returned_lines):
                limitations.append(f"Line detail is capped at {params.limit} rows; aggregates include all matching lines.")
            items = [{"measure": "ORDERED_PROCUREMENT_VALUE", "ordered_value": total,
                "currency": "INR", "ordered_quantity": matched_quantity,
                "line_count": matched_line_count, "returned_line_count": len(returned_lines), "lines": returned_lines,
                "financial_semantics": "Canonical quantity × PO unit price; ordered commitment, not invoice value or cash paid."}]
            evidence.append(_evidence(db, tool_name=tool_name, values=items[0],
                source_ids=[str(row[k]) for row in returned_lines for k in ("po_id", "po_line_id")],
                entity_ids={"SUPPLIER": sorted({str(row["supplier_id"]) for row in returned_lines}),
                    "PRODUCT": sorted({str(row["sku_id"]) for row in returned_lines}), "WAREHOUSE": sorted({str(row["warehouse_id"]) for row in returned_lines})},
                effective_date=effective_date, units={"ordered_value": "INR", "ordered_quantity": "units", "unit_price": "INR per unit"}, currency="INR",
                assumptions=["Cancelled purchase orders are excluded from ordered value."],
                limitations=limitations))

    elif isinstance(params, InvoiceDiscrepancyInput):
        selected_invoices = _rows(db, """SELECT * FROM invoices
            WHERE (CAST(:invoice AS text) IS NULL OR invoice_id=:invoice)
              AND (CAST(:supplier AS text) IS NULL OR supplier_id=:supplier)
            ORDER BY invoice_date,invoice_id""", {"invoice": params.invoice_id, "supplier": params.supplier_id})
        if selected_invoices:
            selected_invoice_ids = [row["invoice_id"] for row in selected_invoices]
            selected_lines = _rows(db, "SELECT * FROM invoice_lines WHERE invoice_id=ANY(:ids) ORDER BY invoice_id,invoice_line_id", {"ids": selected_invoice_ids})
            selected_line_ids = sorted({row["po_line_id"] for row in selected_lines})
            related_invoice_ids = _rows(db, "SELECT DISTINCT invoice_id FROM invoice_lines WHERE po_line_id=ANY(:line_ids)", {"line_ids": selected_line_ids}) if selected_line_ids else []
            audit_invoice_ids = sorted({row["invoice_id"] for row in related_invoice_ids} | set(selected_invoice_ids))
            invoices = _rows(db, "SELECT * FROM invoices WHERE invoice_id=ANY(:ids) ORDER BY invoice_date,invoice_id", {"ids": audit_invoice_ids})
            invoice_lines = _rows(db, "SELECT * FROM invoice_lines WHERE invoice_id=ANY(:ids) ORDER BY invoice_id,invoice_line_id", {"ids": audit_invoice_ids})
            line_ids = sorted({row["po_line_id"] for row in invoice_lines})
            po_lines = _rows(db, "SELECT * FROM purchase_order_lines WHERE po_line_id=ANY(:ids)", {"ids": line_ids}) if line_ids else []
            po_ids = list({row["po_id"] for row in po_lines})
            orders = _rows(db, "SELECT * FROM purchase_orders WHERE po_id=ANY(:ids)", {"ids": po_ids}) if po_ids else []
            receipts = _rows(db, "SELECT * FROM goods_receipts WHERE po_line_id=ANY(:ids) ORDER BY received_at,receipt_id", {"ids": line_ids}) if line_ids else []
            match_results = {row["invoice_id"]: row for row in match_invoices(invoices, invoice_lines, orders, po_lines, receipts)}
            po_by_line = {row["po_line_id"]: row for row in po_lines}
            order_by_id = {row["po_id"]: row for row in orders}
            received: defaultdict[str, int] = defaultdict(int)
            for row in receipts:
                received[row["po_line_id"]] += row["received_qty"]
            cumulative_invoiced: defaultdict[str, int] = defaultdict(int)
            cumulative_by_invoice_line: dict[str, int] = {}
            cumulative_sources_by_invoice_line: dict[str, tuple[list[str], list[str]]] = {}
            lines_by_invoice: defaultdict[str, list[dict]] = defaultdict(list)
            for invoice_line in invoice_lines:
                lines_by_invoice[invoice_line["invoice_id"]].append(invoice_line)
            source_invoice_ids: defaultdict[str, list[str]] = defaultdict(list)
            source_invoice_line_ids: defaultdict[str, list[str]] = defaultdict(list)
            for audit_invoice in invoices:
                for audit_line in lines_by_invoice[audit_invoice["invoice_id"]]:
                    cumulative_invoiced[audit_line["po_line_id"]] += audit_line["invoiced_qty"]
                    cumulative_by_invoice_line[audit_line["invoice_line_id"]] = cumulative_invoiced[audit_line["po_line_id"]]
                    source_invoice_ids[audit_line["po_line_id"]].append(audit_invoice["invoice_id"])
                    source_invoice_line_ids[audit_line["po_line_id"]].append(audit_line["invoice_line_id"])
                    cumulative_sources_by_invoice_line[audit_line["invoice_line_id"]] = (
                        list(source_invoice_ids[audit_line["po_line_id"]]),
                        list(source_invoice_line_ids[audit_line["po_line_id"]]),
                    )
            items = []
            for invoice in selected_invoices:
                matched = match_results[invoice["invoice_id"]]
                detail_lines = []
                for row in invoice_lines:
                    if row["invoice_id"] != invoice["invoice_id"]:
                        continue
                    po_line = po_by_line[row["po_line_id"]]
                    po = order_by_id[po_line["po_id"]]
                    detail_lines.append({"invoice_line_id": row["invoice_line_id"], "po_id": po["po_id"],
                        "po_line_id": po_line["po_line_id"], "sku_id": po_line["sku_id"],
                        "warehouse_id": po_line["warehouse_id"], "ordered_qty": po_line["ordered_qty"],
                        "received_qty": received[po_line["po_line_id"]], "invoiced_qty": row["invoiced_qty"],
                        "quantity_discrepancy": row["invoiced_qty"]-received[po_line["po_line_id"]],
                        "cumulative_invoiced_qty": cumulative_by_invoice_line[row["invoice_line_id"]],
                        "cumulative_quantity_discrepancy": cumulative_by_invoice_line[row["invoice_line_id"]]-received[po_line["po_line_id"]],
                        "cumulative_supporting_invoice_ids": cumulative_sources_by_invoice_line[row["invoice_line_id"]][0],
                        "cumulative_supporting_invoice_line_ids": cumulative_sources_by_invoice_line[row["invoice_line_id"]][1],
                        "order_unit_price": po_line["unit_price"], "invoice_unit_price": row["unit_price"],
                        "price_discrepancy": row["unit_price"]-po_line["unit_price"],
                        "matching_reasons": matched["reasons"],
                        "supporting_receipt_ids": [x["receipt_id"] for x in receipts if x["po_line_id"] == po_line["po_line_id"]]})
                item = {**invoice, **matched, "lines": detail_lines}
                if params.classification is None or item["classification"] == params.classification:
                    items.append(item)
            items = items[:params.limit]
            for item in items:
                source_ids = [str(item["invoice_id"])] + [str(row["invoice_line_id"]) for row in item["lines"]]
                source_ids.extend(str(row["po_id"]) for row in item["lines"])
                source_ids.extend(str(row["po_line_id"]) for row in item["lines"])
                source_ids.extend(str(invoice_id) for row in item["lines"] for invoice_id in row["cumulative_supporting_invoice_ids"])
                source_ids.extend(str(line_id) for row in item["lines"] for line_id in row["cumulative_supporting_invoice_line_ids"])
                source_ids.extend(str(receipt_id) for row in item["lines"] for receipt_id in row["supporting_receipt_ids"])
                evidence.append(_evidence(db, tool_name=tool_name, values=item, source_ids=source_ids,
                    entity_ids={"INVOICE": [str(item["invoice_id"])], "PURCHASE_ORDER": sorted({str(row["po_id"]) for row in item["lines"]}),
                        "PURCHASE_ORDER_LINE": sorted({str(row["po_line_id"]) for row in item["lines"]}), "PRODUCT": sorted({str(row["sku_id"]) for row in item["lines"]})},
                    effective_date=effective_date, units={"ordered_qty": "units", "received_qty": "units", "invoiced_qty": "units", "quantity_discrepancy": "units", "price_discrepancy": "INR per unit"}, currency="INR"))

    elif isinstance(params, AlternativeSuppliersInput):
        required_date = params.required_date or effective_date + timedelta(days=4)
        product = db.execute(text("SELECT sku_id FROM products WHERE sku_id=:sku"), {"sku": params.sku_id}).scalar_one_or_none()
        if product is not None:
            suppliers = _rows(db, "SELECT supplier_id,name,status FROM suppliers ORDER BY supplier_id")
            all_relationships = _rows(db, "SELECT * FROM supplier_products WHERE sku_id=:sku AND approved ORDER BY supplier_id", {"sku": params.sku_id})
            candidates = rank_suppliers(sku_id=params.sku_id, required_quantity=params.required_quantity,
                required_date=required_date, suppliers=suppliers, relationships=all_relationships, as_of=effective_date)
            supplier_names = {row["supplier_id"]: row["name"] for row in suppliers}
            contracts = _rows(db, "SELECT contract_id,version,supplier_id,valid_from,valid_until,status FROM contracts WHERE valid_from<=:date AND valid_until>=:date AND status='ACTIVE' ORDER BY supplier_id,contract_id,version", {"date": required_date})
            contracts_by_supplier: dict[str, list[dict]] = defaultdict(list)
            for contract in contracts:
                contracts_by_supplier[contract["supplier_id"]].append(contract)
            items = []
            relationship_by_supplier = {row["supplier_id"]: row for row in all_relationships}
            for candidate in candidates:
                relationship = relationship_by_supplier.get(candidate.supplier_id)
                relationship_valid = bool(relationship and relationship["valid_from"] <= required_date <= relationship["valid_until"])
                row = {**candidate.__dict__, "sku_id": params.sku_id,
                    "supplier_name": supplier_names.get(candidate.supplier_id),
                    "supplier_status": next((s["status"] for s in suppliers if s["supplier_id"] == candidate.supplier_id), None),
                    "lead_time_days": relationship["lead_time_days"] if relationship else None,
                    "available_capacity": relationship["available_capacity"] if relationship else None,
                    "minimum_order_quantity": relationship["minimum_order_quantity"] if relationship else None,
                    "capacity_period": relationship["capacity_period"] if relationship else None,
                    "contract_validity": contracts_by_supplier.get(candidate.supplier_id, []),
                    "product_eligibility": relationship_valid,
                    "feasibility_limitations": []}
                if not relationship_valid:
                    row["feasible"] = False
                    row["weighted_score"] = None
                    row["reasons"] = tuple([*row["reasons"], "PRODUCT_RELATIONSHIP_NOT_VALID_FOR_REQUIRED_DATE"])
                    row["feasibility_limitations"].append("Approved supplier-product relationship is not valid on the required date; feasibility is not asserted.")
                if not row["contract_validity"]:
                    row["feasible"] = False
                    row["weighted_score"] = None
                    row["reasons"] = tuple([*row["reasons"], "CONTRACT_NOT_VALID_OR_UNAVAILABLE"])
                    row["feasibility_limitations"].append("No active contract was found for the required date; feasibility is not asserted.")
                items.append(row)
            items = [row for row in items if params.supplier_id is None or row["supplier_id"] == params.supplier_id]
            for item in items:
                rel = relationship_by_supplier.get(item["supplier_id"])
                ids = [f"{item['supplier_id']}:{params.sku_id}"]
                ids.extend(f"{c['contract_id']}:{c['version']}" for c in item["contract_validity"])
                evidence.append(_evidence(db, tool_name=tool_name, values=item, source_ids=ids,
                    entity_ids={"SUPPLIER": [item["supplier_id"]], "PRODUCT": [params.sku_id], "CONTRACT": [c["contract_id"] for c in item["contract_validity"]]},
                    effective_date=effective_date, units={"lead_time_days": "days", "proposed_quantity": "units", "unit_cost": "INR per unit", "available_capacity": "units per " + str(rel["capacity_period"]) if rel else "unknown"}, currency="INR",
                    limitations=item["feasibility_limitations"]))

    elif isinstance(params, RiskDetailsInput):
        supplier_known = not params.supplier_id or db.execute(text("SELECT EXISTS(SELECT 1 FROM suppliers WHERE supplier_id=:id)"), {"id": params.supplier_id}).scalar_one()
        clauses = ["status='ACTIVE'", "(CAST(:sku AS text) IS NULL OR sku_id=:sku)", "(CAST(:warehouse AS text) IS NULL OR warehouse_id=:warehouse)", "(CAST(:supplier AS text) IS NULL OR supplier_id=:supplier)"]
        rows = _rows(db, f"SELECT * FROM risk_alerts WHERE {' AND '.join(clauses)} ORDER BY score DESC,risk_id LIMIT :limit",
            {"sku": params.sku_id, "warehouse": params.warehouse_id, "supplier": params.supplier_id, "limit": params.limit}) if supplier_known else []
        current_version = _operational_version(db) or 0
        items = []
        if not rows and params.sku_id and supplier_known:
            pairs = _rows(db, "SELECT sku_id,warehouse_id,safety_stock FROM inventory_policies WHERE sku_id=:sku AND (CAST(:warehouse AS text) IS NULL OR warehouse_id=:warehouse) ORDER BY warehouse_id LIMIT :limit",
                {"sku": params.sku_id, "warehouse": params.warehouse_id, "limit": params.limit})
            for pair in pairs:
                sku_id, warehouse_id = pair["sku_id"], pair["warehouse_id"]
                position = _inventory_position(db, sku_id, warehouse_id, effective_date)
                if position is None:
                    continue
                stop_date = effective_date + timedelta(days=30)
                demand = _rows(db, "SELECT demand_id,demand_date,quantity FROM demand_records WHERE sku_id=:sku AND warehouse_id=:warehouse AND demand_type='PLANNED' AND demand_date>=:start AND demand_date<:stop ORDER BY demand_date,demand_id",
                    {"sku": sku_id, "warehouse": warehouse_id, "start": effective_date, "stop": stop_date})
                receipts = _rows(db, """SELECT s.current_eta date,greatest(s.shipped_qty-coalesce(r.received,0),0) quantity,
                    s.shipment_id reference,po.supplier_id,s.current_eta,s.original_eta
                    FROM shipments s JOIN purchase_order_lines l USING(po_line_id) JOIN purchase_orders po USING(po_id)
                    LEFT JOIN (SELECT shipment_id,sum(received_qty) received FROM goods_receipts GROUP BY shipment_id) r USING(shipment_id)
                    WHERE l.sku_id=:sku AND l.warehouse_id=:warehouse AND s.status<>'DELIVERED'
                      AND greatest(s.shipped_qty-coalesce(r.received,0),0)>0 ORDER BY s.current_eta,s.shipment_id""",
                    {"sku": sku_id, "warehouse": warehouse_id})
                projected = project_inventory(start_date=effective_date, available_inventory=position["available"],
                    safety_stock=int(position["safety_stock"]), demand=demand, receipts=receipts, horizon=30)
                delayed = any(row["current_eta"] > row["original_eta"] or row["current_eta"] < effective_date for row in receipts)
                alternative = bool(db.execute(text("""SELECT EXISTS(SELECT 1 FROM supplier_products sp
                    JOIN suppliers s USING(supplier_id) WHERE sp.sku_id=:sku AND sp.approved AND s.status='ACTIVE'
                      AND sp.valid_from<=:date AND sp.valid_until>=:date AND sp.available_capacity>0)"""),
                    {"sku": sku_id, "date": effective_date}).scalar_one())
                otif, otif_sample = None, 0
                if params.supplier_id:
                    supplier_orders = _rows(db, "SELECT po_id,supplier_id,order_date,status FROM purchase_orders WHERE supplier_id=:id", {"id": params.supplier_id})
                    supplier_lines = _rows(db, "SELECT po_line_id,po_id,ordered_qty,due_date,unit_price FROM purchase_order_lines WHERE po_id IN (SELECT po_id FROM purchase_orders WHERE supplier_id=:id)", {"id": params.supplier_id})
                    supplier_receipts = _rows(db, "SELECT receipt_id,po_line_id,received_qty,received_at FROM goods_receipts WHERE po_line_id IN (SELECT po_line_id FROM purchase_order_lines WHERE po_id IN (SELECT po_id FROM purchase_orders WHERE supplier_id=:id))", {"id": params.supplier_id})
                    metrics = calculate_supplier_metrics(params.supplier_id, orders=supplier_orders, lines=supplier_lines,
                        receipts=supplier_receipts, invoices=[], start=effective_date-timedelta(days=90), end=effective_date)
                    otif, otif_sample = metrics["otif_percent"], metrics["otif_denominator"]
                calculated = score_risk(supplier_id=params.supplier_id, sku_id=sku_id, warehouse_id=warehouse_id,
                    projection=projected, delayed_supply=delayed, has_alternative=alternative,
                    otif_percent=otif, otif_sample=otif_sample, horizon=30,
                    operational_version=current_version, calculated_at=datetime.combine(effective_date,time.min,tzinfo=timezone.utc))
                item = {**calculated.__dict__, "score_semantics": "severity indicator, not a probability",
                    "freshness": {"freshness": "UNPERSISTED", "operational_version": current_version},
                    "_persisted": False,
                    "supporting_business_records": {"inventory_ledger_ids": position["ledger_refs"],
                        "reservation_ids": position["reservation_refs"], "demand_ids": [row["demand_id"] for row in demand],
                        "shipment_ids": [row["reference"] for row in receipts]}}
                if position["freshness_state"] == "STALE_SOURCE":
                    item["freshness"]["freshness"] = "STALE_SOURCE"
                    item["freshness"]["snapshot_on_hand_delta"] = position["snapshot_on_hand_delta"]
                    item["freshness"]["snapshot_reserved_delta"] = position["snapshot_reserved_delta"]
                rows.append(item)
        for row in rows:
            if row.pop("_persisted", True) is False:
                items.append(row)
            else:
                row["score_semantics"] = "severity indicator, not a probability"
                row["freshness"] = classify_freshness(current_version, row["operational_version"], [])
                items.append(row)
            entity_ids = {"PRODUCT": [str(row["sku_id"])], "WAREHOUSE": [str(row["warehouse_id"])]}
            if row["supplier_id"]:
                entity_ids["SUPPLIER"] = [str(row["supplier_id"])]
            source_ids = [str(row["risk_id"])]
            source_records = row.get("supporting_business_records", {})
            source_ids.extend(str(source_id) for values in source_records.values() if isinstance(values, list) for source_id in values)
            evidence.append(_evidence(db, tool_name=tool_name, values=row,
                source_ids=source_ids, entity_ids=entity_ids,
                effective_date=row.get("effective_business_date") or effective_date,
                freshness=row["freshness"].get("freshness", "UNKNOWN"),
                units={"score": "severity points, not probability"},
                assumptions=["Risk scores are deterministic severity indicators.", "Condition contributions come from the persisted record or the same deterministic risk engine when no projection is stored."]))
        if rows and any(item["freshness"].get("freshness") != "FRESH" for item in items):
            warnings.append("One or more risk projections are unpersisted or differ from the current operational/source snapshot.")

    if not items:
        state = RetrievalState.EMPTY_RESULT
    latency_ms = round((perf_counter() - started) * 1000, 3)
    return {"state": state, "items": items, "evidence": evidence, "warnings": warnings,
        "error_classification": "NOT_FOUND" if state == RetrievalState.EMPTY_RESULT else None, "latency_ms": latency_ms}
