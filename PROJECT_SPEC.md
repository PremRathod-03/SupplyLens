# SupplyLens AI — Project specification

Act as a senior AI/ML engineer, software architect, full-stack developer and cloud engineer. You are responsible for implementing SupplyLens AI according to the following specifications.

## 1. Project identity

**Project name:** SupplyLens AI

**Full title:** Cloud-Native Supply Chain Risk and Procurement Intelligence Using Adaptive Multi-Source RAG

**Domain:** Enterprise AI, Supply Chain Management and Procurement Intelligence.

**Primary cloud:** Microsoft Azure.

**Budget constraint:** Zero personal expenditure. Use open-source software, free service quotas and eligible student credits. Do not provision paid cloud infrastructure without explicit approval.

## 2. Project objective

Build an enterprise supply chain intelligence platform that combines:

- Operational supply chain analytics.
- Supplier performance monitoring.
- Procurement and inventory management.
- Supplier disruption simulation.
- Deterministic risk calculations.
- Hybrid document RAG.
- Domain knowledge-graph-augmented RAG.
- Structured SQL retrieval.
- Adaptive multi-source retrieval.
- Corrective retrieval.
- Evidence-grounded LLM responses.
- Quantitative RAG evaluation.
- Microsoft Azure deployment.

This is not a generic chatbot. The AI copilot is one component of a larger operational business application.

## 3. Business context

The application will use a fictional furniture distribution company named Arbor Furniture Distribution Pvt. Ltd.

The planned synthetic enterprise dataset will include:

- 30 suppliers.
- 100 product SKUs: 75 finished products and 25 components.
- Three warehouses: Bengaluru, Mumbai and Delhi NCR.
- Approximately 400 purchase orders.
- 1,000 purchase order lines.
- 600 invoices.
- 30 initial supplier contracts.
- 90 days of historical demand.
- A 30-day inventory projection horizon.
- Simulated supplier disruptions and shipment delays.

Use INR as the initial business currency.

PostgreSQL will be the canonical source of business truth. Neo4j and document search indexes will be derived representations.

Phase 1 implements the synthetic baseline locally. Phase 4A adds deterministic synthetic enterprise PDFs, local content-addressed storage, scoped metadata, versioning and ingestion. The reference date defaults to 2026-10-01, with 90 historical days and 30 planned days. The approved chair disruption is an isolated counterfactual. See docs/data and docs/architecture/database-schema.md.

Phase 4B adds local PyMuPDF extraction, conservative normalization, structured table candidates, section-aware parent-child chunking, and persisted processing results. Embeddings, retrieval, reranking and generation remain later phases.

## 4. Finalized system architecture

The planned architecture consists of:

1. Synthetic ERP data, procurement documents and simulated business events.
2. Data validation and ingestion.
3. PostgreSQL canonical database.
4. Neo4j knowledge graph.
5. Hybrid document search index.
6. SQL retrieval engine.
7. Graph retrieval engine.
8. Hybrid document retrieval engine.
9. Adaptive query router.
10. Dependency-aware retrieval orchestration.
11. Evidence fusion.
12. Corrective retrieval.
13. LLM generation.
14. Citation and numerical verification.
15. React-based enterprise application.

The architecture must follow a modular monolithic design initially.

Do not introduce unnecessary microservices, Kubernetes, Kafka or multi-agent frameworks.

## 5. Finalized technology stack

### Backend

- Python 3.12.
- FastAPI.
- Pydantic.
- SQLAlchemy 2.
- Alembic.
- PostgreSQL.
- pgvector.
- Neo4j Community Edition.
- Pytest.
- Ruff.
- Mypy.

### Frontend

- React.
- TypeScript.
- Vite.
- Tailwind CSS.
- shadcn/ui.
- TanStack Query.
- Recharts.
- Cytoscape.js.

### Future AI integrations

- BAAI/bge-small-en-v1.5 embeddings.
- BAAI/bge-reranker-base.
- Sentence Transformers.
- BM25.
- Cosine similarity.
- Reciprocal Rank Fusion.
- SQLGlot.
- Microsoft Foundry / Azure OpenAI.
- Groq.
- Ollama.
- RAGAS.
- OpenTelemetry.
- Langfuse.

### Infrastructure

- Docker.
- Docker Compose.
- GitHub Actions.
- Azure Bicep.
- Azure Container Apps.
- Azure AI Search.
- Azure Blob Storage.
- Azure Document Intelligence.
- Microsoft Foundry.
- Azure Application Insights.

Future integrations should remain documented but must not be unnecessarily installed or activated during Phase 0.

## 6. Permanent engineering principles

Follow these throughout development:

- Maintain clear separation between business logic and AI logic.
- Keep inventory calculations, risk scoring, procurement metrics and invoice reconciliation deterministic.
- Use provider abstraction to avoid dependence on a single LLM provider.
- PostgreSQL is the canonical source of operational data.
- Graph and search projections must eventually maintain synchronization metadata.
- All AI retrieval tools must be read-only.
- Never allow autonomous procurement or financial actions.
- Never expose secrets or commit credentials.
- Treat uploaded documents as untrusted data.
- Maintain reproducible datasets and experiments.
- Implement features incrementally.
- Add tests alongside implementation.
- Never fabricate test results or benchmark outcomes.
- Do not silently change architectural decisions.

## Phase 4C retrieval boundary

The approved Phase 4C implementation uses `BAAI/bge-small-en-v1.5` locally with 384-dimensional L2-normalized vectors in pgvector and an independent BM25 index (`k1=1.5`, `b=0.75`). Retrieval candidates are filtered by current document version and access scope before ranking. Dense and sparse scores are never combined. The Evaluation Lab is diagnostic only; Phase 4D owns hybrid fusion, reranking and answer generation.

## Delivery milestones

1. Local engineering foundation and health API.
2. Seeded ERP schema, fixtures and ingestion validation.
3. Deterministic analytics and disruption simulation.
4. Read-only SQL, graph and hybrid retrieval.
5. Adaptive orchestration, citations and evaluation.
6. Budget-approved Azure deployment and observability.
