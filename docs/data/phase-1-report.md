# Phase 1 implementation report

## Outcome and initial inspection

The existing modular monolith now serves a local synthetic enterprise baseline. Before changes, the project repository was clean. We inspected the specification, status, operating instructions, ADRs, diagrams, SQL connection lifecycle, empty Alembic versions directory, Compose services, API factory and React routes. Phase 0 passed five backend unit tests, one database test, one frontend test, static checks and a production build before implementation.

## Canonical schema and actual population

The frozen Alembic revision 001_enterprise applied to the existing database. SQLAlchemy Core models define master, sourcing, procurement, finance, stock, document and system tables. The [entity relationship diagram](../architecture/database-schema.md) includes all declared foreign keys. The [data dictionary](data-dictionary.md) lists columns and keys.

| Table | Verified rows |
|---|---:|
| invoices | 600 |
| products | 100 |
| contracts | 30 |
| documents | 0 |
| shipments | 1,124 |
| suppliers | 30 |
| warehouses | 3 |
| event_outbox | 0 |
| invoice_lines | 600 |
| demand_records | 36,000 |
| goods_receipts | 1,061 |
| business_events | 28,361 |
| purchase_orders | 400 |
| inventory_ledger | 28,361 |
| bill_of_materials | 30 |
| dataset_manifests | 1 |
| supplier_products | 175 |
| inventory_policies | 300 |
| inventory_snapshots | 300 |
| purchase_order_lines | 1,000 |
| projection_sync_state | 0 |
| inventory_reservations | 300 |

## Reproducibility and integrity

The database manifest is exported to data/manifests/arbor-1.0.json. Seed 42, generator 1.0 and reference date 2026-10-01 produced 75 finished goods and 25 components. Historical demand covers 90 consecutive days and future demand covers 30. Two independent generator runs reproduced the same content. A changed seed and date produced a different digest. Repeated seed operations verified the installed rows and retained their identifiers.

SHA-256: `e1a992d108761c28bd3a9b7494a3a34af012a9dad4f8bfc9e85cc5162b028ee7`

All ten SQL checks passed against the database. They cover sourcing approvals, shipment limits, dispatch and receipt chronology, receipt limits, receipt-to-ledger matching, running physical balances, snapshot reconciliation, assembly direction, invoice matching and billed quantity limits. Schema tests exercised foreign keys, positive quantities, invoice uniqueness, fixed-point prices and simultaneous contract versions.

## Demonstration and exceptions

The Bengaluru position for dining chair SKU023 holds 45 units with five reserved. Shipment SH0001 on S014 order PO0001 brings 60 on day 3. The next five days consume 50. Postponing arrival to day 8 creates a day-5 shortfall of ten. Adding 30 from S021 on day 4 leaves 20. The original schedule leaves 50. Machine-readable expected results and nine labelled anomaly cases reside in data/fixtures. Rejected invoice inputs stay outside the baseline.

## API and frontend

All routes below are read-only under /api/v1. Lists accept page, page_size, q and allowlisted sort columns. Prefix the sort field with a minus sign for descending order. Exact supplier_id, sku_id, warehouse_id and status filters apply where the returned resource contains those fields.

| Resource | Routes |
|---|---|
| Suppliers and products | /suppliers, /suppliers/{supplier_id}, /products, /products/{sku_id} |
| Locations and inventory | /warehouses, /inventory |
| Procurement and invoices | /purchase-orders, /purchase-orders/{po_id}, /shipments, /invoices |
| Provenance and health | /dataset/summary, /health/live, /health/ready |

Overview displays database totals and provenance. Suppliers supports search, paging and approved-product drilldown. Procurement displays orders and shipments. Inventory supports product search and warehouse selection. Browser checks against the running local stack exercised all four workspaces, supplier navigation and the Bengaluru inventory filters. UI tests exercised loading and failure states. Risk Monitor, Documents, AI Copilot and Evaluation Lab retain their planned states.

## Verification and acceptance

| Acceptance area | Verified evidence |
|---|---|
| Schema and quantities | Migrated local PostgreSQL, actual counts above, precision and constraint tests |
| Demand and reproducibility | Fixed calendar windows, independent generation, re-seed verification and checksum |
| Integrity and stock | Ten SQL checks, row-level comparison, three hundred reconciled stock positions |
| Scenario and anomalies | Default fixture tests, day-5 calculations, exception and rejection examples |
| API | Actual paginated lists, relations, filters, empty results, ordering, errors and trace IDs |
| Frontend | Chrome end-to-end inspection and three Vitest tests |
| Regression and quality | Eight backend unit tests, three PostgreSQL/infrastructure integration tests, Ruff, Mypy, ESLint, TypeScript and Vite build |
| Local operation | Existing Docker services and development servers. No cloud provisioning |
| Documentation | Versioned schema, ER diagram, dictionary, seed strategy, scenario, ADR, manifest and project status |

## Changes and operational decisions

Implementation is in backend/app/db/models/enterprise.py, backend/migrations/versions/001_enterprise.py, backend/app/ingestion/{enterprise,dataset}.py, backend/app/domain/lifecycle.py, backend/app/api/business.py and backend/app/schemas/business.py. Configuration, Alembic metadata, app registration, the backend dependency lock and Makefile were updated. Frontend changes are in App.tsx, pages/Business.tsx, style.css and rendering tests. Database tests are in backend/tests/test_enterprise.py. Project-level documentation and the data, architecture and ADR directories describe these changes.

ADR 004 records transactional seeding, core table models, immutable baseline selection and the separation of hypothetical receipts. The seed is the only operational write path. Before adding incremental writers, enforce cross-row rules within each new write transaction. Ground-truth anomaly IDs refer to the default configuration. GitHub-hosted CI execution remains unverified. The local test client emits an upstream HTTPX deprecation warning. Vite reports ignored client directives from dependencies.

## Reproduce and inspect

From the repository root run:

```sh
make setup
make up
make migrate
make seed
make validate-data
make data-summary
make lint test integration
make dev
```

The same configuration can be replayed. For a different baseline, select a separate empty local database. The accepted baseline is ready for Phase 2 deterministic analytics and simulation design. Future model, retrieval and cloud work remain outside this deliverable.
