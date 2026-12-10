# SupplyLens AI — Phase 1 Implementation Report

## 1. Executive summary

Phase 1 establishes PostgreSQL as the canonical operational data store for Arbor Furniture Distribution Pvt. Ltd. The implementation adds a versioned relational schema, deterministic synthetic data generation, transactional seeding, manifest checksums, cross-row integrity validation, labelled demonstration fixtures, read-only business APIs, and data-backed Overview, Suppliers, Procurement, and Inventory workspaces.

The default local baseline uses seed `42`, generator version `1.0`, reference date `2026-10-01`, INR monetary values, and Asia/Kolkata timestamps. No Azure resources, commercial LLM APIs, paid cloud services, or external enterprise data were used.

Phase 1 does not implement risk scoring, forecasting, supplier ranking, document ingestion, vector search, GraphRAG, text-to-SQL, adaptive routing, LLM generation, RAG evaluation, or Azure deployment.

## 2. Implementation status

| Area | Status | Evidence |
|---|---|---|
| Canonical PostgreSQL schema | Completed | Alembic revision `001_enterprise` applied locally |
| Deterministic synthetic generator | Completed | Same seed and reference date reproduce the stored checksum |
| Dataset validation | Completed | Ten SQL integrity checks and row-level checksum comparison pass |
| Business read APIs | Completed | Pagination, filters, allowlisted sorting, details, errors, and trace IDs tested |
| Frontend integration | Completed | Overview, supplier, procurement, and inventory records are API-backed |
| Controlled anomaly fixtures | Completed | Nine labelled cases stored under `data/fixtures` |
| Phase 0 regression behavior | Completed | Health API, linting, types, tests, and build remain operational |
| GitHub-hosted CI run | Unverified | Workflow exists, no hosted run was executed in this environment |
| Cloud deployment | Pending | Explicitly excluded from Phase 1 |

Phase 1 is marked complete for the implemented local scope. The unverified CI execution and pending Phase 2 features are recorded as limitations, rather than represented as completed work.

## 3. Architecture

The system remains a modular monolith. FastAPI owns request tracing, error responses, readiness checks, and read-only business routes. PostgreSQL is the canonical source for operational records. Neo4j remains connected infrastructure and is not populated as a second business-data source.

```mermaid
flowchart LR
  Browser[React and Vite] -->|GET /api/v1| API[FastAPI modular monolith]
  API -->|SQLAlchemy read queries| PG[(PostgreSQL canonical store)]
  API -->|readiness probe| Neo4j[(Neo4j connection)]
  Seed[Seed command] -->|transactional inserts| PG
  Validate[Integrity validator] -->|checks and checksum| PG
  PG --> Manifest[Dataset manifest]
```

```mermaid
flowchart TD
  Config[Seed, reference date, generator version] --> Generator[Deterministic generator]
  Generator --> Masters[Master and sourcing records]
  Masters --> Procurement[Orders, lines, shipments, receipts]
  Procurement --> Ledger[Inventory ledger and business events]
  Ledger --> Snapshots[Derived inventory snapshots]
  Procurement --> Finance[Invoices and invoice lines]
  Masters --> Contracts[Versioned contracts]
  Masters --> BOM[Finished-product BOM relationships]
  Masters & Procurement & Ledger & Finance & Contracts & BOM --> Checks[Cross-row integrity checks]
  Checks --> Manifest[Checksum and validation manifest]
```

```mermaid
flowchart LR
  UI[Overview, suppliers, procurement, inventory] --> Query[Allowlisted query builder]
  Query --> Page[Pagination and sorting]
  Page --> Read[Read-only SQL]
  Read --> Response[Pydantic response schemas]
  Response --> UI
```

## 4. Technical implementation

The database model is implemented with SQLAlchemy Core metadata in `backend/app/db/models/enterprise.py`. The migration is generated into `backend/migrations/versions/001_enterprise.py`. Tables are grouped across master data, supplier sourcing, BOM and policy data, procurement, shipment and receipt lifecycle, inventory, finance, documents, event foundation, projection synchronization, and dataset provenance.

The generator in `backend/app/ingestion/enterprise.py` uses Python `Random`, seeded Faker, Decimal, stable identifiers, a fixed reference date, deterministic iteration order, and timezone-aware timestamps. It generates warehouses, suppliers, products, approved supplier-product relationships, BOMs, inventory policies, versioned contracts, 400 purchase orders, exactly 1,000 purchase order lines, shipments, receipts, ledger movements, demand, reservations, snapshots, invoices, and invoice lines.

The seed and validation workflow in `backend/app/ingestion/dataset.py` uses a local-database guard, transaction isolation, a manifest-table lock, foreign-key insertion order, batched inserts, cross-row SQL checks, and a SHA-256 digest over canonical rows. A second seed run verifies the existing dataset instead of duplicating it. A different configuration requires a separate empty local database.

Lifecycle transitions are explicitly allowlisted in `backend/app/domain/lifecycle.py`. The Phase 1 write path is the seed transaction. Future incremental writers must enforce equivalent cross-row rules under concurrency.

## 5. Files created, modified, or deleted

### Created

- `backend/app/db/models/enterprise.py` — canonical SQLAlchemy tables and indexes.
- `backend/app/domain/lifecycle.py` — allowed status transitions.
- `backend/app/ingestion/enterprise.py` — deterministic synthetic generator.
- `backend/app/ingestion/dataset.py` — seed, validate, summary, manifest and checksum workflow.
- `backend/app/api/business.py` — read-only supplier, product, warehouse, procurement, inventory, and summary routes.
- `backend/app/schemas/business.py` — Pydantic response models.
- `backend/migrations/versions/001_enterprise.py` — canonical schema migration.
- `backend/tests/test_enterprise.py` — generator, schema, scenario, integration, and API tests.
- `data/fixtures/arbor-chair-delay.json` — signature scenario ground truth.
- `data/fixtures/anomalies.json` — nine labelled anomaly and rejection cases.
- `data/manifests/arbor-1.0.json` — verified synthetic manifest.
- `docs/adr/004-synthetic-baseline.md` — baseline and transactional seeding decision.
- `docs/architecture/database-schema.md` — implemented ER diagram.
- `docs/data/data-dictionary.md` — table and field descriptions.
- `docs/data/synthetic-data-strategy.md` — reproducibility strategy.
- `docs/data/dataset-integrity.md` — validation strategy and limitations.
- `docs/data/demo-scenario.md` — Bengaluru chair disruption scenario.
- `frontend/src/pages/Business.tsx` — API-backed business screens.
- `frontend/src/pages/Business.test.tsx` — frontend data and failure-state tests.

### Modified

- `backend/app/config.py` — dataset seed and reference-date settings.
- `backend/app/main.py` — business router registration.
- `backend/migrations/env.py` — model metadata registration.
- `backend/pyproject.toml` and `backend/uv.lock` — Faker and Phase 1 tooling dependencies.
- `Makefile` — `seed`, `validate-data`, and `data-summary` commands.
- `frontend/src/App.tsx` and `frontend/src/style.css` — routes, tables, filters, and metrics.
- `.env.example`, `README.md`, `PROJECT_SPEC.md`, `PROJECT_STATUS.md`, `CHANGELOG.md`, and architecture documentation.

### Deleted

No files were deleted.

## 6. Data flow

`make seed` loads configuration, generates the stable in-memory dataset, inserts rows in foreign-key order inside one transaction, runs integrity checks, calculates a checksum, and writes the manifest. Inventory receipts generate corresponding ledger movements through the generator. Snapshots are calculated from ledger balances and active reservations. The APIs read those persisted values without recalculating or inventing operational metrics.

The frontend uses TanStack Query to call `/api/v1` endpoints through the Vite proxy. The Overview page reads dataset provenance and counts. Supplier search reads paginated supplier rows and follows supplier detail links to approved sourcing records. Procurement reads orders and shipments. Inventory reads ledger-derived snapshots and applies SKU search and warehouse filters.

## 7. Database changes

The migration adds these canonical tables: `warehouses`, `suppliers`, `products`, `supplier_products`, `bill_of_materials`, `inventory_policies`, `contracts`, `purchase_orders`, `purchase_order_lines`, `shipments`, `goods_receipts`, `business_events`, `inventory_ledger`, `inventory_reservations`, `demand_records`, `inventory_snapshots`, `invoices`, `invoice_lines`, `documents`, `event_outbox`, `projection_sync_state`, and `dataset_manifests`.

Important constraints include primary and foreign keys, positive quantities, nonnegative monetary values, date ordering, allowed status values, supplier-product uniqueness, contract version uniqueness, supplier-scoped invoice-number uniqueness, and ledger indexes for SKU, warehouse, and event time. Cross-row rules are validated transactionally by the dataset validator.

Verified baseline counts are recorded in the checked-in manifest.

| Table | Rows |
|---|---:|
| suppliers | 30 |
| products | 100 |
| warehouses | 3 |
| supplier_products | 175 |
| bill_of_materials | 30 |
| inventory_policies | 300 |
| contracts | 30 |
| purchase_orders | 400 |
| purchase_order_lines | 1,000 |
| shipments | 1,124 |
| goods_receipts | 1,061 |
| business_events | 28,361 |
| inventory_ledger | 28,361 |
| inventory_reservations | 300 |
| demand_records | 36,000 |
| inventory_snapshots | 300 |
| invoices | 600 |
| invoice_lines | 600 |
| documents | 0 |
| event_outbox | 0 |
| projection_sync_state | 0 |
| dataset_manifests | 1 |

## 8. API changes

New read-only endpoints under `/api/v1` are:

- `GET /suppliers`
- `GET /suppliers/{supplier_id}`
- `GET /products`
- `GET /products/{sku_id}`
- `GET /warehouses`
- `GET /purchase-orders`
- `GET /purchase-orders/{po_id}`
- `GET /shipments`
- `GET /invoices`
- `GET /inventory`
- `GET /dataset/summary`

List endpoints provide pagination. Search, exact filters, and allowlisted sorting are supported where the resource exposes the relevant fields. Invalid identifiers, invalid sort fields, invalid pagination, empty searches, and database-unavailable responses use the existing trace-aware error envelope. Phase 0 health endpoints remain available at `/health/live` and `/health/ready`.

## 9. Frontend changes

Overview displays actual supplier, SKU, warehouse, and purchase-order counts, the synthetic-data indicator, and the fixed reference date. Suppliers displays searchable and paginated supplier rows plus approved-product detail. Procurement displays purchase orders and shipments. Inventory displays SKU, product, warehouse, on-hand, reserved, available, and safety-stock values with product search and warehouse selection.

Loading, empty, and API failure states are represented in the business screens. Risk Monitor, Documents, AI Copilot, and Evaluation Lab remain labelled planned modules and contain no fabricated AI results or operational KPIs.

## 10. Testing results

Observed local results from the Phase 1 verification run:

- Backend unit tests: `8 passed, 3 deselected` when running the full backend command. The deselected tests are integration-marked.
- PostgreSQL and infrastructure integration tests: `3 passed`.
- Frontend tests: `2 test files passed, 3 tests passed`.
- Ruff: passed.
- Mypy: passed with no issues in 25 source files.
- ESLint: passed.
- TypeScript check: passed.
- Vite production build: passed.
- Browser verification: passed for Overview totals, supplier search and detail, Procurement shipment display, and filtered Inventory values.
- Database validator: all ten checks passed.

Known warnings were an upstream Starlette HTTPX test-client deprecation warning and Vite messages about ignored `use client` directives in dependencies. Neither caused a failed test or build.

## 11. Verification evidence

Commands executed included:

```sh
make migrate
make seed
make validate-data
make data-summary
make lint
make test
make integration
```

The observed dataset checksum is:

`e1a992d108761c28bd3a9b7494a3a34af012a9dad4f8bfc9e85cc5162b028ee7`

The browser check loaded `http://127.0.0.1:5173`, observed Overview totals of 30 suppliers, 100 SKUs, 3 warehouses, and 400 purchase orders, followed supplier `S014`, loaded the Bengaluru inventory filter for `SKU023`, and observed 45 on hand, 5 reserved, and 40 available. The backend readiness endpoint reported PostgreSQL and Neo4j connected during the run.

## 12. Performance metrics

No formal performance benchmark was requested or run. The implementation uses database-side pagination, allowlisted sorting, indexed foreign-key columns, a composite inventory ledger index, and a single query per list response plus a count query. Throughput, latency under load, and query plans remain unmeasured.

## 13. Security review

Safeguards include local-only Compose database bindings, environment-based secrets, excluded `.env` files, no cloud credentials in the repository, read-only business APIs, allowlisted sorting, bounded page sizes, Pydantic response validation, request trace IDs, and a local-development guard for seeding. Uploaded document contents are not ingested in this phase.

Remaining concerns include development credentials and database access being suitable only for local use, no authentication or authorization on the business APIs, no production network policy, no document malware scanning because document ingestion is pending, and no concurrency-tested incremental write path. These concerns are outside the local Phase 1 scope and must be addressed before deployment.

## 14. Cost assessment

No paid cloud resources were provisioned. No Azure, Groq, Foundry, commercial LLM, or paid API credits were consumed. Docker images, Python packages, and npm packages were used locally.

## 15. Architecture deviations

- SQLAlchemy Core tables are used for the canonical schema instead of declarative ORM model classes. This keeps the schema explicit and lets the deterministic generator insert stable dictionaries. The repository keeps SQLAlchemy as its database abstraction and can add repositories later.
- The Phase 1 generator creates `business_events` and `inventory_ledger` records together, while the outbox worker and projection consumers remain unimplemented. This supports future event processing without introducing a background worker prematurely.
- The required anomaly cases are represented as labelled fixtures and rejection-test inputs. They are not inserted as invalid canonical rows, preserving database integrity.
- Neo4j is connected for readiness and remains empty of business projections. This follows the Phase 1 exclusion of graph population.

## 16. Known bugs and limitations

- There is no authentication or authorization layer.
- The frontend does not yet expose invoice table navigation even though the invoice API exists.
- The synthetic baseline has no persisted document records, outbox rows, or projection cursor rows by design.
- Incremental business writes are not exposed. The seed transaction is the only operational write path.
- No production deployment or hosted CI execution was verified.
- Upstream dependency warnings remain as described in the testing section.

## 17. Technical debt

Future work should add repository abstractions, transactional domain services for incremental lifecycle changes, stronger database-level cross-row enforcement where practical, API authentication and authorization, OpenAPI examples, query-plan review, invoice UI integration, and a CI matrix that runs infrastructure tests on a supported PostgreSQL and Neo4j service setup.

## 18. Acceptance criteria checklist

| Criterion | Result | Evidence or reason |
|---|---|---|
| PostgreSQL migrations succeed | Passed | `make migrate` and integration tests |
| 30 suppliers | Passed | Manifest and API test |
| 100 SKUs | Passed | Manifest and API test |
| 3 warehouses | Passed | Manifest and API test |
| 1,000 PO lines | Passed | Manifest, generator test, summary API |
| 600 invoices | Passed | Manifest and API test |
| 30 initial contracts | Passed | Manifest and schema test |
| 90 historical demand days | Passed | Generator test and manifest configuration |
| Reproducible generation | Passed | Same checksum under repeated generation and seed replay |
| Dataset integrity validation | Passed | Ten validator checks |
| Ledger and snapshot agreement | Passed | Validator and integration tests |
| Signature demonstration scenario | Passed | Fixture and scenario tests |
| Controlled anomaly ground truth | Passed | Nine labelled fixture records and tests |
| Read-only business APIs | Passed | API integration tests and OpenAPI routes |
| Supplier page uses seeded data | Passed | Chrome check and frontend tests |
| Procurement page uses seeded data | Passed | Chrome check and frontend build |
| Inventory page uses seeded data | Passed | Chrome check and inventory API test |
| Phase 0 functionality preserved | Passed | Health, unit, lint, type, build, and readiness checks |
| Available tests and checks pass | Passed | Results in section 10 |
| Documentation matches implementation | Passed | This report, data docs, ER diagram, manifest, status, and changelog |
| No paid cloud services created | Passed | Local Docker and package verification |
| Hosted CI execution | Unverified | No GitHub-hosted run was available |
| Formal performance benchmark | Unverified | No benchmark was requested or executed |

## 19. Reproduction instructions

From `/Users/premrathod/Documents/Projects/supplylens-ai`:

```sh
make setup
make up
make migrate
make seed
make validate-data
make data-summary
make lint
make test
make integration
make dev
```

Open `http://127.0.0.1:5173` for the application and `http://127.0.0.1:8000/docs` for the API. `make down` stops the containers without removing named volumes. Use a separate local database when changing `DATASET_SEED` or `DATASET_REFERENCE_DATE`.

## 20. Next phase readiness assessment

The local canonical data foundation is ready for Phase 2 design and implementation. The baseline provides stable suppliers, products, warehouses, sourcing, orders, shipments, receipts, ledger movements, demand, stock snapshots, invoices, contracts, event identities, anomaly labels, and a signature disruption fixture. Phase 2 should begin only with an explicit new assignment. This report does not authorize implementation of the next phase.
