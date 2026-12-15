# SupplyLens AI

SupplyLens AI is a local supply chain intelligence portfolio application. It helps analysts investigate inventory, procurement, supplier dependencies and contract obligations using operational records and cited evidence. All enterprise records and documents are synthetic, representing the fictional Arbor Furniture Distribution company.

## Features and stack

- Operations console for suppliers, procurement, inventory, invoices and risk scenarios.
- Adaptive retrieval across canonical PostgreSQL SQL, Neo4j relationships and document search (pgvector, BGE embeddings and BM25).
- AI Copilot with optional Groq Free generation, citation and numerical checks, clarification, partial answers and basic follow-up.
- FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL/pgvector, Neo4j, React, TypeScript and Vite.

```mermaid
flowchart LR
  UI[React console / Copilot] --> API[FastAPI]
  API --> R[Adaptive retrieval and evidence fusion]
  R --> SQL[(PostgreSQL / pgvector)]
  R --> G[(Neo4j projection)]
  R --> D[Document retrieval / BM25]
  R --> L[Groq Free optional]
  L --> V[Citation and numeric validation]
  V --> API
```

## Run locally

Install Docker with Compose, uv, Python 3, Node.js 24 and npm. From the repository root:

```sh
make setup
make up
make migrate
make seed
make dev
```

Open http://localhost:5173 and http://127.0.0.1:8000/docs. Existing database volumes require their original passwords. Ctrl+C stops development servers; `docker compose stop` stops databases while retaining volumes.

For a fresh installation, document retrieval additionally needs the corpus and projections. Follow the Makefile targets `generate-documents`, `ingest-documents`, `process-documents`, `build-bm25`, and `embed-documents` with `PROFILE=dev`; embeddings require the configured local model. Graph projection setup is described by the graph synchronization commands in the backend. Existing populated databases can be reused.

`make setup` creates a private `.env`. Keep database passwords and analytics credentials local. To enable live Copilot generation, set `LLM_PROVIDER=groq_free`, `GROQ_API_KEY` and `GROQ_FREE_TIER_CONFIRMED=true` only for a confirmed Free account. Without these, operational views remain available. Do not commit `.env`. No Azure resources are required.

## Demonstration

### Access and deployment

Local development defaults to unauthenticated access. To exercise roles, set `AUTH_ENABLED=true` and distinct `VIEWER_TOKEN`, `ANALYST_TOKEN`, `OPERATOR_TOKEN` values in your ignored `.env`. Enter a token at the workspace screen. Viewers can read and ask questions; operators can use enabled administrative routes. Production mode requires distinct tokens and disables development mutations. Scope is currently limited to the synthetic `LOCAL_DEMO` dataset. Rate limits are per process; use a private TLS gateway and shared controls before public use.

Deployment preparation includes backend and frontend Dockerfiles, CI image builds and a private Azure Container Apps Bicep template. See `infra/deployment/README.md` for prerequisites, validation and rollback. Azure has not been deployed or verified. Local database volumes can be stopped with `docker compose stop`.

Open **AI Copilot** and ask:

- How much SKU023 inventory is available at WH001?
- What late delivery credit applies under S014 contract?
- Which products depend on S014?

Expand a citation to inspect its source. Ask an underspecified inventory question to see clarification, or follow up on a resolved supplier. Generation sends selected synthetic evidence to Groq.

## Verification and limits

Phase 6B’s 54-case readiness regression matched 54 labels with zero false READY; labels were inspected during fixes and exact passage recall was unmeasured. Phase 6C passed 24 focused backend tests and 12 frontend tests; representative live SQL, document, graph and combined answers were checked. The browser verified SKU023/WH001 at 40 units and clarification. These are local results; broad final regression and deeper security verification remain deferred. Model variability, free quotas, basic follow-up, local authorization and non-atomic source snapshots limit production use. Azure deployment is deferred.

## Portfolio summary

Built a supply chain intelligence console with PostgreSQL, Neo4j and document retrieval, a grounded LLM Copilot, role controls and deployment templates. The local demo covers inventory, contract evidence and supplier dependencies. Phase 7 focused checks and a live contract response passed; cloud deployment, load testing and comprehensive security verification remain unverified.
