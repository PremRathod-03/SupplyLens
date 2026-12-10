# Changelog

## Phase 4C — Transformer embeddings, dense retrieval and BM25

Added the typed BGE embedding provider (`BAAI/bge-small-en-v1.5`, 384 dimensions, CPU-first), exact token-limit enforcement, migration 006 pgvector embedding and sparse-index metadata, resumable full-corpus embedding, independent cosine dense retrieval, BM25 with enterprise identifier tokenization, retrieval APIs, Retrieval Lab, evaluation seed labels, manifests and architecture documentation. The full current corpus has 7,670 persisted embeddings and a 7,670-document BM25 manifest. Browser screenshots and formal 30–50-question metrics remain unverified and are documented as follow-up debt; Phase 4D is not started.

## Phase 4B — Document extraction, normalization and parent-child chunking

Added typed local PyMuPDF extraction, page and block provenance, conservative normalization, section and clause identification, deterministic table candidates, versioned processing runs, parent-child chunking, processing APIs, extraction/chunk inspection UI, quality manifests, and Phase 4B browser evidence. The full active corpus contains 1,030 CHUNKED documents, 1,060 pages, 1,000 tables, 7,670 parents, and 7,670 children. Backend and frontend verification passed. Phase 4C is not started.

## Phase 4A — Synthetic enterprise documents and ingestion infrastructure

Added deterministic ReportLab generation for 1,030 baseline PDFs and a 30-document development profile, signature ground truth, isolated evaluation manifest, content-addressed local storage, PDF validation, idempotent ingestion, metadata/version/entity-link persistence, document APIs, safe PDF content delivery, and a functional Documents workspace. The clean isolated backend suite passed 34 tests, frontend tests passed 6, and lint, typing, and build checks passed. Phase 4B is not started.

## Phase 3 — Enterprise frontend and operational experience

Implemented the responsive eight-route operations console with React Query-backed control tower, supplier detail and cross-module navigation, procurement tabs, invoice reconciliation evidence, inventory projection controls, risk freshness and scenario simulation. Added accessible shell navigation, planned-module labels, frontend architecture/design documentation, browser workflow screenshots, and the Phase 3 implementation report. Frontend checks pass: ESLint, TypeScript, 3 Vitest tests, and Vite production build. Phase 4 is not started.

## Phase 2D — Approved for local portfolio development

Phase 2 is complete with documented technical debt. Worker process-kill/restart and terminal retry exhaustion remain mandatory checks before cloud deployment. See [project status](PROJECT_STATUS.md).

Corrected version-aware freshness, genuine scenario transformations, and durable worker claim/process/failure transactions. Added isolated PostgreSQL tests for rollback, concurrent receipts, idempotency, retries, lease recovery, endpoint consistency, simulation isolation, and all supported scenarios. Focused PostgreSQL suite: 13 passed; backend unit suite: 13 passed, 16 deselected. A process-kill restart and terminal retry exhaustion test remain narrow operational debt; see the final Phase 2D report.

## Phase 2 — Deterministic intelligence foundation

Added the fixed business clock, inventory projection service, supplier and procurement metrics, cumulative invoice matching, explainable risk scoring, SQL dependency analysis, alternative supplier ranking, isolated signature simulation, operational state tables, local event processing, outbox worker foundation, intelligence APIs, dashboard metrics, Risk Monitor, architecture docs, and the Phase 2 implementation report. The interim report records the pre-Phase-2B state.

## Phase 2B — Integration verification

Restored local Docker verification, applied migration 002, preserved the Phase 1 baseline checksum while excluding mutable operational tables from replay validation, passed PostgreSQL integration tests, verified the event/outbox happy path, added development mutation gating, and completed live API/frontend smoke checks. Invoice and full simulator workspaces, concurrency/recovery coverage, and production authorization remain pending. See `docs/reports/PHASE_02B_IMPLEMENTATION_REPORT.md`.

## Phase 2C — Final closure implementation

Added migration 003 for durable risk evidence and outbox lease/retry metadata; integrated risk recalculation into worker completion; added immutable-table baseline replay; expanded simulation scenarios; added invoice reconciliation and signature simulator UI; and verified live PostgreSQL risk persistence, signature curves, API behavior, browser screens, linting, typing, tests, and build.

## Phase 1 — Canonical enterprise data

Added the versioned ERP schema, deterministic Arbor generator, manifest validation, labelled scenario fixtures, read-only APIs, four data-backed workspaces and PostgreSQL regression tests.

Added the mandatory Phase 1 implementation report at `docs/reports/PHASE_01_IMPLEMENTATION_REPORT.md` with actual verification evidence, acceptance results, limitations, cost assessment, security review, and reproduction instructions.

## 0.1.0 — Phase 0

Added the FastAPI health API, database connection lifecycle, loopback-only Compose infrastructure, migration scaffold, responsive React shell, live system status, developer commands and CI checks.
