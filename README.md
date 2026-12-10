# SupplyLens AI

SupplyLens AI is an operational supply-chain and procurement platform for the fictional Arbor Furniture Distribution Pvt. Ltd. Phase 3 provides a responsive operational console over the deterministic Phase 1/2 data and projection APIs.

## Run locally

Install Git, uv, Node.js 24 with npm, Make and Docker with Compose. On macOS, Docker Desktop supplies Compose. Start Docker before starting the databases. uv selects Python 3.12 for the backend. A Python 3 interpreter runs the setup helpers.

```sh
make setup
make up
make migrate
make seed
make validate-data
make generate-documents PROFILE=dev
make ingest-documents PROFILE=dev
make validate-documents PROFILE=dev
make process-documents PROFILE=dev
make validate-chunks PROFILE=dev
make build-bm25 PROFILE=dev
make embed-documents PROFILE=dev
make validate-retrieval
make dev
```

Visit http://localhost:5173 for the application and http://127.0.0.1:8000/docs for OpenAPI. Setup creates private, randomized local database passwords in .env. Keep those passwords when reusing named volumes. Change ports in .env to resolve conflicts. Vite proxies /api to the backend.

| Command | Purpose |
|---|---|
| make data-summary | Inspect the manifest and actual counts |
| make seed | Install or verify the same synthetic version |
| make validate-data | Reconcile stored rows and verify the checksum |
| make generate-documents PROFILE=dev | Generate the 30-document development corpus |
| make ingest-documents PROFILE=dev | Idempotently ingest generated PDFs |
| make validate-documents PROFILE=dev | Verify stored bytes, metadata and entity links |
| make process-documents PROFILE=dev | Extract pages and build parent-child chunks |
| make validate-chunks PROFILE=dev | Re-run processing validation for the selected profile |
| make document-summary PROFILE=dev | Inspect ingestion job counts |
| make test | Backend unit tests, frontend rendering and production build |
| make lint | Ruff, Mypy, ESLint and TypeScript |
| make integration | Verify both running databases and pgvector |
| make down | Stop containers and retain data |
| make audit-chunks | Audit active child chunk sizes and tokenizer samples |
| make validate-tokenizer | Print enterprise identifier tokenizer samples |
| make embed-documents PROFILE=full | Resumable CPU-first BGE embeddings |
| make build-bm25 PROFILE=full | Build the versioned BM25 manifest |
| make validate-retrieval | Run fast dense/BM25 unit tests |

On Windows use WSL or run the commands listed in the Makefile directly, using python in place of python3. Ctrl+C stops the development servers.

## Code map

Start with backend/app/main.py for request tracing, errors and health endpoints. Connections live in backend/app/db/connections.py. The React routes live in frontend/src/App.tsx. The status panel checks both health endpoints when opened.

The local stack uses FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL with pgvector, Neo4j Community, React, TypeScript, Vite and TanStack Query. PROJECT_SPEC.md records future integrations. PROJECT_STATUS.md records verification and outstanding work.

Phase 3 routes are Overview, Suppliers, Procurement, Inventory, Risk Monitor, Documents, AI Copilot and Evaluation Lab. The last three are explicitly planned modules; no unimplemented AI capability is implied.

Phase 4A makes Documents functional with generated baseline PDFs, local content-addressed storage, metadata filters, provenance, safe previews and an awaiting-extraction state. It does not provide text extraction or retrieval.

Phase 4B adds local PyMuPDF extraction, normalized page text, table candidates, section-aware parent-child chunks, processing status, and chunk inspection. Phase 4C adds local BGE embeddings, pgvector dense retrieval, independent BM25 retrieval, and the retrieval debugging workspace at `/evaluation`. Hybrid fusion, reranking, and generated answers remain future work.

See docs/data for the data dictionary, fixture strategy, integrity checks and chair disruption scenario. Read-only business endpoints are listed in the local OpenAPI documentation.
