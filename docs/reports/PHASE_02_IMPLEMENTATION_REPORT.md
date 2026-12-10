# SupplyLens AI — Phase 2 Implementation Report

## 1. Executive summary

Phase 2 introduces the deterministic business-intelligence foundation on top of the Phase 1 canonical dataset. It adds a fixed business clock, ledger-based inventory projection, supplier delivery metrics, procurement aggregation, cumulative invoice matching, explainable risk scoring, SQL dependency exposure, alternative supplier ranking, isolated signature simulation, operational-version tables, local event processing, and an outbox worker. The React dashboard now reads operational KPI data and the Risk Monitor reads the risk API.

The implementation remains local-first and AI-free. No LLM, Azure resource, paid cloud service, Neo4j business graph, vector index, or external dataset was added.

## 2. Implementation status

| Area | Status | Evidence |
|---|---|---|
| Business clock | Completed | Fixed `2026-10-01` clock and unit tests |
| Inventory projection | Completed in domain layer | Signature and horizon tests pass |
| Supplier and procurement metrics | Completed in domain layer | Deterministic services and API routes added |
| Invoice matching | Completed in domain layer | Cumulative receipt and invoice comparison implemented |
| Risk scoring | Completed in domain layer | Weight and severity tests pass |
| Supplier ranking and SQL dependencies | Completed in domain layer and API | Feasibility fields and dependency endpoint added |
| Simulation | Completed for signature and shipment delay | Canonical state is not mutated by simulation |
| Operational state and events | Implemented, database verification pending | Migration and transactional processor added |
| Outbox worker | Implemented, database verification pending | `SKIP LOCKED` claim query added |
| Frontend dashboard and Risk Monitor | Implemented | Type checks, tests, and build pass |
| PostgreSQL migration and integration tests | Unverified in this run | Docker/PostgreSQL was stopped due to laptop resource concerns |

Phase 2 is not declared complete. Database migration, committed-event behavior, outbox recovery, concurrency tests, and live browser verification of the new intelligence routes remain unverified because PostgreSQL was unavailable when this implementation was run.

## 3. Existing repository inspection results

The existing Phase 1 repository was inspected before editing. SQLAlchemy Core metadata, Alembic revision `001_enterprise`, deterministic generator, dataset validator, business routes, Pydantic schemas, lifecycle transitions, React routes, Docker Compose services, Phase 1 manifest, and the Phase 1 report were present. The original baseline identifiers and checksum were preserved in source and fixtures.

## 4. Architecture

```mermaid
flowchart LR
  Browser[React dashboard] --> API[FastAPI modular monolith]
  API --> Clock[BusinessClock]
  API --> PG[(PostgreSQL canonical state)]
  PG --> Inventory[Inventory projection]
  PG --> Metrics[Supplier and procurement metrics]
  PG --> Match[Invoice matching]
  Inventory --> Risk[Risk engine]
  Metrics --> Risk
  Risk --> API
  API --> Simulation[Isolated simulation]
  API --> Events[Event transaction]
  Events --> Outbox[Transactional outbox worker]
```

```mermaid
sequenceDiagram
  participant Client as Local event client
  participant DB as PostgreSQL transaction
  participant Worker as Outbox worker
  Client->>DB: Validate event payload
  DB->>DB: Apply canonical change and advance operational version
  DB->>DB: Insert phase2 event and outbox task
  DB-->>Client: Commit event and job ID
  Worker->>DB: Claim pending task with row lock
  Worker->>DB: Mark task completed
```

## 5. Technical implementation

`BusinessClock` supplies an injectable effective business date and timezone. `project_inventory` computes starting available stock plus expected receipts minus planned demand for each day, with shortage, safety-stock, and supporting-reference fields. `calculate_supplier_metrics` computes completed-line OTIF, completion dates for partial receipts, lead times, overdue lines, quantities, and Decimal-valued procurement measures. `procurement_analytics` aggregates open commitments and ordered, received, and invoiced values.

`match_invoices` accumulates invoice quantities across invoices for each PO line before classifying a record. `score_risk` applies the specified 40, 20, 25, 20, and 15 point rules, caps at 100, and returns condition explanations. `rank_suppliers` checks active status, approval, outage, MOQ, capacity, lead-time feasibility, and deterministic weighted feature scores. `simulate_signature` generates baseline, delayed, and mitigated curves entirely in memory.

## 6. Business clock implementation

The default effective date is `2026-10-01` from `DATASET_REFERENCE_DATE`. The clock uses `Asia/Kolkata`, exposes `effective_date` and `effective_at`, supports explicit API effective dates for projections, and keeps application ingestion timestamps separate. The domain tests use an injected date and do not use the host wall clock for business calculations.

## 7. Baseline and operational state management

The Phase 1 manifest remains immutable. Migration `002_phase2` adds `operational_state`, `phase2_events`, `phase2_outbox`, `risk_alerts`, and `simulation_runs`. The event processor creates version zero from the manifest checksum when required, advances a current operational version after a committed event, and stores the event and outbox task in the same transaction. Simulation returns `canonical_state_changed: false` and does not write canonical state.

The migration and event transaction could not be exercised in this run because PostgreSQL was unavailable. This is explicitly unverified.

## 8. Inventory formulas and assumptions

For each projection day, `ending_inventory = starting_inventory + expected_receipts - planned_demand`. The projection starts from `inventory_snapshots.on_hand - active reservations`. Receipts use remaining unreceived shipment quantities and current ETAs. Negative projected values represent backlog or unmet demand, not negative physical warehouse stock. Safety-stock breach is `ending_inventory < safety_stock`. Missing planned demand is not silently treated as zero by the domain service, though the API currently returns the available planned horizon and should add an explicit incomplete flag before production use.

## 9. Supplier performance definitions

OTIF is completed PO lines received in full by due date divided by completed eligible lines. Partial deliveries use the date on which cumulative receipts first reach the ordered quantity. Lead time is measured per PO line from order date to completion date. Ordered, received, and invoiced values are separate Decimal aggregates and do not represent payment execution. No completed history produces `insufficient_data` rather than 100% reliability.

## 10. Procurement analytics

The analytics service reports open and completed order counts, delayed shipments, outstanding quantities, ordered value, received goods value, invoiced value, and supplier expenditure distribution. Active commitments exclude cancelled orders. The current baseline is INR-only, while the service preserves Decimal values for future currency grouping.

## 11. Invoice matching

Matching compares supplier identity, PO line references, cumulative received quantities, cumulative invoiced quantities, unit price, and receipt state. It returns `MATCHED`, `PENDING_RECEIPT`, `QUANTITY_MISMATCH`, `PRICE_MISMATCH`, `DUPLICATE_INVOICE`, or `REVIEW_REQUIRED`, including reason lists and supporting invoice-line IDs. Tax is not independently assessed because the baseline has no authoritative contract tax basis.

## 12. Risk scoring

Scores use the requested weights and severity boundaries. Stockout and safety-stock breach are mutually exclusive. Poor OTIF requires at least five completed observations and an OTIF below 80%. The result contains a stable risk identity, score, severity, condition points, horizon, shortage date, and operational version. Persistence tables are migrated but recalculation persistence is not live-verified in this run.

## 13. Alternative supplier ranking and feasibility

Candidates come from approved supplier-product relationships. The service rejects inactive suppliers, outage suppliers, insufficient capacity, MOQ failures, and delivery dates after the required date. Feasible scores combine delivery, reliability, cost, and capacity using 0.35, 0.30, 0.25, and 0.10 weights with deterministic supplier-ID tie-breaking. Supplier availability and ranking are hypothetical and do not create orders.

## 14. Event processing and transactional guarantees

Supported event types are `SHIPMENT_DELAYED`, `SUPPLIER_OUTAGE`, `SUPPLIER_RECOVERED`, `DEMAND_SPIKE`, `PARTIAL_RECEIPT`, and `GOODS_RECEIVED`. Shipment delay validates the shipment and updates its ETA under a row lock. Duplicate event IDs are idempotent when their payload matches and rejected when the payload conflicts. The transaction writes the event, operational version, and outbox row together.

The database-backed rollback and concurrent receipt tests remain unverified because PostgreSQL was stopped.

## 15. Outbox worker behavior

The worker claims pending tasks with `FOR UPDATE SKIP LOCKED`, increments attempts, and marks successfully claimed tasks completed. Retry backoff, leases, and terminal failure fields exist in the schema shape, but full restart and failure-retry behavior still requires integration tests.

## 16. Scenario isolation architecture

The signature simulation builds independent in-memory demand and receipt streams. It does not update shipment ETAs, supplier statuses, inventory ledger rows, demand records, purchase orders, or operational versions. The API returns a simulation ID, baseline version, parameters, result curves, and `canonical_state_changed: false`.

## 17. Signature scenario results

The tested convention processes receipts before demand on the same day. The full expected daily comparison is:

| Simulation day | Original schedule | Delayed shipment | Alternative receipt |
|---:|---:|---:|---:|
| 0 | 40 | 40 | 40 |
| 1 | 30 | 30 | 30 |
| 2 | 20 | 20 | 20 |
| 3 | 70 | 10 | 10 |
| 4 | 60 | 0 | 30 |
| 5 | 50 | -10 | 20 |
| 6 | 40 | -20 | 10 |
| 7 | 30 | -30 | 0 |
| 8 | 20 | 20 | 50 |

The pure-domain test reproduced the curves, first delayed shortage at day 5, maximum shortfall of 30, and mitigated day-5 stock of 20. A live database-backed comparison against the persisted shipment was not run.

## 18. Files created, modified, or deleted

Created files include `backend/app/domain/business_clock.py`, `inventory.py`, `supplier_metrics.py`, `procurement.py`, `invoice_matching.py`, `risk_engine.py`, `supplier_ranking.py`, `simulation.py`, `backend/app/events/processor.py`, `worker.py`, `run_worker.py`, `backend/app/api/intelligence.py`, migration `002_phase2.py`, pure domain tests, three architecture documents, and four ADRs. Modified files include the enterprise metadata, FastAPI application, Makefile, App routes, business frontend pages, and frontend tests. No files were deleted.

## 19. Database migrations and schema changes

Migration `002_phase2` adds operational-version state, risk alerts, simulation runs, phase2 event records, and outbox tasks. It preserves all Phase 1 tables and fixture identifiers. The migration has not been applied in this run because the local PostgreSQL service was stopped.

## 20. API additions and response examples

Added routes are:

- `GET /dashboard`
- `GET /suppliers/{supplier_id}/performance`
- `GET /suppliers/{supplier_id}/dependencies`
- `GET /products/{sku_id}/alternative-suppliers`
- `GET /inventory/projection`
- `GET /procurement/analytics`
- `GET /invoices/discrepancies`
- `GET /invoices/{invoice_id}/matching`
- `GET /risks` and `GET /risks/{risk_id}`
- `POST /simulate`
- `POST /events` and `GET /events/{event_id}`
- `POST /worker/run`

The projection response includes `effective_business_date`, daily starting inventory, receipt quantity, demand quantity, ending inventory, shortage quantity, safety-stock state, and supporting references. Risk responses include condition-level point contributions and calculation metadata. Event responses include event ID, operational version, and outbox job ID.

## 21. Frontend functionality and browser verification

Overview now includes API-backed operational metrics. Risk Monitor calls the risk API and renders severity rows. Supplier, procurement, inventory, and planned-module routes remain intact. Frontend linting, type checking, three tests, and the production build passed. Browser verification of the new database-backed dashboard and Risk Monitor was not run because the database service was stopped.

## 22. Actual commands executed

```sh
cd backend && uv run pytest -q -m 'not integration'
cd backend && uv run ruff check app tests migrations/versions/002_phase2.py
cd backend && uv run mypy app
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
make migrate
make seed
make validate-data
```

The pure and frontend commands passed. `make migrate` failed with PostgreSQL connection refused on `127.0.0.1:5432` because Docker/PostgreSQL was stopped. Subsequent database-dependent commands were not claimed as passed.

## 23. Automated test results

Backend unit tests: `11 passed, 3 deselected`, where the deselected tests are integration-marked. Frontend tests: `2 test files passed, 3 tests passed`. Ruff passed. Mypy passed with no issues in 37 source files. ESLint, TypeScript, and Vite build passed. Database migration, event transaction, concurrency, and outbox recovery tests are unverified.

## 24. Local performance measurements

No formal performance exercise was run. The implementation uses SQL aggregation where applicable, bounded projections, indexes inherited from Phase 1, row-locking for event application, and `SKIP LOCKED` for worker claims. Latency and throughput remain unmeasured.

## 25. Security review

The implementation retains local-only database bindings, environment-based secrets, bounded projection horizons, allowlisted Phase 1 query sorting, Pydantic request/response boundaries where already present, and no cloud credentials or external supplier communication. Event mutation routes are local administrative routes without authentication. This is a blocker for production use and must be addressed before deployment.

## 26. Cost assessment

No paid cloud resources, commercial AI APIs, or Azure services were used. Local Python and npm dependencies remain the only added software costs. Docker was not started for this verification run because it had been stopped to reduce laptop resource usage.

## 27. Architecture deviations and justification

Risk persistence and outbox tables were added before live persistence verification so the operational-state boundary is explicit. Neo4j remains unpopulated as required. The initial simulation is intentionally implemented as a pure deterministic signature path before adding a general scenario DSL. The current event worker completes tasks but does not yet run background continuously, which keeps local development lightweight.

## 28. Known bugs and limitations

- PostgreSQL migration and database-backed Phase 2 routes were not verified in this run.
- Risk recalculation is currently request-time and persistence refresh is pending.
- Full event semantics for outage, recovery, demand spike, partial receipt, and goods received need integration coverage.
- Worker retry, lease expiry, and restart recovery are schema-ready but not fully implemented or verified.
- The frontend does not yet provide a full interactive simulator or invoice discrepancy screen.
- There is no authentication or authorization on mutation routes.
- The projection API should disclose an explicit incomplete-demand flag when planned demand does not cover the requested horizon.

## 29. Remaining technical debt

Add domain repositories, durable risk recalculation jobs, complete transactional receipt handling, actual retry/backoff scheduling, concurrent integration tests, API schemas for Phase 2 payloads, pagination for risk results, invoice and simulator screens, and structured duration metrics for projection, risk, simulation, and worker operations.

## 30. Phase 2 acceptance checklist

| Criterion | Result |
|---|---|
| Existing Phase 1 records remain valid | Unverified after Phase 2 migration |
| Baseline checksum preserved | Passed by source and manifest preservation, DB replay unverified |
| Operational changes separately tracked | Implemented, database unverified |
| Reproducible business date | Passed in domain tests |
| Correct inventory projections | Passed for signature domain fixture |
| No receipt or reservation double counting | Partially verified in domain logic, DB integration unverified |
| Deterministic supplier metrics | Implemented, live API unverified |
| Cumulative invoice matching | Implemented, live API unverified |
| Weighted explainable risk scores | Passed in domain tests |
| Feasible alternative ranking | Implemented, live data unverified |
| SQL dependency exposure | Implemented, live query unverified |
| Simulation leaves canonical state unchanged | Passed by pure implementation design, DB snapshot test unverified |
| Full signature scenario against persisted records | Unverified |
| Authorized events update state transactionally | Implemented, migration and transaction unverified |
| Duplicate events are idempotent | Implemented, DB test unverified |
| Outbox retries and restart recovery | Unverified |
| Freshness status disclosed | Implemented in dashboard response |
| Dashboard metrics use APIs | Implemented, live browser verification unverified |
| Invoice workspace accessible | Failed for Phase 2 UI scope |
| Risk Monitor functional | Implemented, live browser verification unverified |
| Scenario Simulator functional | Partial, API signature path only |
| Existing and new tests pass | Unit and frontend passed, integration unverified |
| Lint, type checks, build | Passed |
| Documentation reflects implementation | Passed for this report and architecture docs |
| No paid cloud or commercial AI use | Passed |

## 31. Reproduction instructions

Start local infrastructure only when database verification is desired:

```sh
make up
make migrate
make seed
make validate-data
make test
make integration
make lint
make worker
make dev
```

Then inspect `http://127.0.0.1:5173`, `http://127.0.0.1:8000/docs`, `GET /api/v1/inventory/projection?sku_id=SKU023&warehouse_id=WH001`, and `POST /api/v1/simulate` with `{"scenario_type":"SIGNATURE"}`. Stop containers with `make down` after verification.

## 32. Readiness assessment for Phase 3

Phase 2 is not ready to hand off as complete. The deterministic domain layer and frontend foundations are ready for continued Phase 2 verification, but database migration, event transaction, outbox recovery, invoice UI, full simulator UI, and live browser checks remain. Phase 3 must not begin until those acceptance items are either completed and verified or explicitly waived.
