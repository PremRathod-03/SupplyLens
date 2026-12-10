# Phase 4C complete for local architectural review with documented limitations

Phase 4C adds exact BGE tokenizer enforcement, local CPU-first BGE embeddings, pgvector persistence, independent dense cosine retrieval, independently implemented BM25 retrieval, enterprise identifier tokenization, retrieval APIs, and a Retrieval Lab. The full current corpus has 7,670 eligible child chunks; 7,670 embeddings are persisted (8 were already valid and 7,662 were generated in the resumable full run). The sparse manifest covers 7,670 chunks with 6,302 vocabulary terms. No hybrid fusion, reranking, LLM generation or Phase 4D work has started.

Verification completed: migration 006, four retrieval unit tests, full BGE embedding run, sparse-index build, representative S014/SKU023/SH0001 queries, backend Ruff/Mypy, frontend ESLint/TypeScript/Vitest/build. SH0001 had no BM25 hit and remains an explicit retrieval failure. Browser screenshots and a full 30–50 question metric run remain unverified; they are recorded as Phase 4C follow-up debt rather than claimed complete.

Phase 4A was accepted for local portfolio development. Phase 4B now provides local PyMuPDF extraction, raw and normalized page text, block coordinates, reading order, table extraction for the generated templates, section and clause recognition, versioned processing runs, deterministic parent-child chunks, processing APIs, and chunk inspection UI. The 30-document development corpus and full 1,030-document baseline both completed with no processing failures. Phase 4C follows with retrieval artifacts documented above.

Phase 4B verification includes 39 clean isolated backend tests with 3 corpus-dependent tests deselected, 3 focused processed-corpus tests, 6 frontend tests, Ruff, Mypy, ESLint, TypeScript, production build, and browser screenshots under docs/demo/screenshots/phase-04b/.

Active full-corpus metrics are 1,030 processing runs, 1,060 pages, 46,320 blocks, 1,000 tables, 7,670 parent chunks, 7,670 child chunks, zero orphan children, and zero child chunks over the 500-token maximum. Token counts use a documented provisional whitespace tokenizer.

Phase 3 was accepted for local portfolio development. Phase 4A provided the deterministic synthetic PDF corpus, local storage and ingestion lifecycle. The full baseline corpus contains 1,030 PDFs and has been ingested and validated. Phase 4B subsequently added extraction, normalization, parent-child chunks, and processing inspection.

Phase 4A verification included a clean isolated backend suite with 34 passed and 1 warning, frontend 6 passed, ESLint, TypeScript, Mypy, Ruff, production build, document API checks, and browser screenshots in docs/demo/screenshots/phase-04a/.

Phase 4A limitations include no extraction, OCR, indexing, embeddings, retrieval, or LLM generation. PDF structural validation is not malware scanning. The Phase 2 worker process-kill/restart and terminal retry-exhaustion checks remain required before cloud deployment.

Phase 3 frontend and operational-experience scope is implemented and locally verified. The eight primary routes are available; Documents, AI Copilot, and Evaluation Lab remain explicitly planned modules. Phase 4 has not started.

New verification: frontend ESLint, TypeScript, three Vitest tests, and the production Vite build pass. Headless Chrome verified desktop, tablet, and mobile layouts, supplier-to-procurement navigation, invoice evidence, inventory projection, risk freshness, and the signature simulator. Screenshots are in `docs/demo/screenshots/phase-03/`. The backend evidence baseline remains 16 PostgreSQL integration tests passed, including the three formerly unverified tests.

Phase 3 technical debt: frontend coverage is still a focused smoke suite rather than a full route/component matrix; browser checks are automated headless checks rather than manual assistive-technology review; and the Phase 2 process-kill/restart and terminal retry-exhaustion checks remain required before cloud deployment.

The project owner approved Phase 2 for local portfolio development and authorized Phase 3. Cloud deployment requires passing both PostgreSQL worker tests below and recording their commands and results in the deployment review.

- [ ] **Process kill and restart.** Kill a worker after its claim commits. Restart it, reclaim the expired lease, and verify the expected projections and a single completed job.
- [ ] **Terminal retry exhaustion.** Trigger failures through the configured attempt limit. Verify the job reaches FAILED, reports a safe diagnostic, and receives no further automatic attempts.

## Historical verification

Phase 2D corrected version-aware freshness, genuine scenario transformations, and durable worker transaction boundaries. The isolated PostgreSQL suite passed 13 focused tests covering rollback, concurrent receipts, idempotency, retry, lease recovery, endpoint consistency, simulation isolation, and all six scenario types. Backend unit tests, lint, Mypy, frontend tests, ESLint, TypeScript and build pass. A process-kill restart and terminal retry exhaustion test remain narrow operational debt; Phase 3 has not started. See `docs/reports/PHASE_02D_IMPLEMENTATION_REPORT.md`.

Phase 1 remains the verified canonical data baseline. Phase 2 now contains deterministic business-clock, inventory projection, supplier metrics, procurement analytics, invoice matching, risk scoring, supplier ranking, SQL dependency, signature simulation, operational-state, event, outbox, and intelligence API foundations. Eleven backend unit tests, frontend tests, linting, type checks, and the frontend build pass.

Phase 2C adds migration 003, durable risk persistence in the outbox worker, leased/retrying outbox processing, generic scenario API support, invoice reconciliation UI, and an interactive signature simulator. Live PostgreSQL, API, frontend, and browser checks pass. Full concurrency/restart failure-injection coverage and production authorization remain deferred; Phase 3 has not started. See [the Phase 2C implementation report](docs/reports/PHASE_02C_IMPLEMENTATION_REPORT.md).

# Phase 0 — Engineering foundation

Implemented the backend and frontend shells, local database infrastructure, migration scaffold, environment setup, tooling, CI workflow and architecture records.

## Local verification

On Apple Silicon macOS, uv selected Python 3.12.13 alongside system Python 3.14.4. Node 24.22.1, npm 11.19.1, Git 2.54.0, Docker 29.4.1 and Compose 5.1.3 were available.

Five backend unit tests and one database integration test passed. The integration test checked readiness against PostgreSQL and Neo4j and confirmed the vector extension. Both containers passed their Compose health checks and Alembic upgraded to head. Ruff and Mypy passed. ESLint, TypeScript, the production build and one frontend rendering test passed.

Starlette reported a deprecation warning for its HTTPX test client. Revisit the test transport during the next dependency refresh. GitHub-hosted CI execution remains unverified.

## Historical Phase 0 handoff

Define the canonical ERP schema and seeded dataset manifest. Business modules, projections, simulations, retrieval, evaluation and Azure deployment remain planned. Dataset distributions, disruption scenarios and cloud hosting require future design decisions.
