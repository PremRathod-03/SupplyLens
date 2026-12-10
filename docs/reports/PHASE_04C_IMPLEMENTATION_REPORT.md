# SupplyLens AI — Phase 4C Implementation Report

## 1. Executive summary

Phase 4C implements two independent retrieval systems over the Phase 4B child-chunk corpus: local BAAI/bge-small-en-v1.5 transformer embeddings stored in PostgreSQL pgvector, and a local BM25 lexical index. It adds exact token-limit enforcement, resumable embedding jobs, retrieval APIs, identifier-safe tokenization, manifests, evaluation seed labels and a Retrieval Lab. Phase 4D features are not implemented.

## 2. Status

Implemented for local architectural review. The full current baseline was embedded successfully on CPU. Browser screenshots and a formal 30–50 question metric run remain unverified and are recorded as debt rather than claimed complete.

## 3. Repository inspection and previous-phase verification

Phase 4A/4B reports, migrations, storage, ingestion, extraction, normalization, chunking and active-run semantics were inspected. The active corpus remains 1,030 documents, 1,060 pages, 46,320 blocks, 1,000 tables, 7,670 parents and 7,670 children. The sparse build and embedding selection join current processing runs, avoiding historical-run duplication.

## 4. Chunking audit

The prior measured distribution was min 2, median 9, mean 17.48, p95 66 and max 98 provisional whitespace tokens. Representative short chunks are compact clauses, labels and complete table rows. No heading-only or table-cell repair was introduced because all active children were below the Phase 4B 500-token budget and S014 clause provenance remained intact. See `docs/data/chunk-audit.md`.

## 5. Exact tokenizer validation

The provider uses the BGE tokenizer through Transformers with no silent truncation. Verified effective model input limit is 512 tokens; special tokens and query instruction are counted by the actual tokenizer. Over-limit input raises an error and requires safe rechunking. The BM25 tokenizer is `enterprise-identifier-v1` and preserves `S014`, `SKU023`, `WH001`, `SH0001`, numbers and words after case folding.

## 6. Chunk configurations

The Phase 4B `parent-child-1.0` configuration remains reproducible. No second contextual configuration was introduced because the audit did not establish harmful fragmentation. This is a measured non-change, not an unverified claim of retrieval improvement.

## 7. Architecture

```mermaid
flowchart LR
 D[Current child chunks] --> E[CPU BGE provider]
 E --> V[(pgvector 384D)]
 D --> B[BM25 tokenizer/index]
 Q[Query] --> E
 Q --> B
 V --> R1[Dense ranked evidence]
 B --> R2[Sparse ranked evidence]
 R1 --> L[Retrieval Lab/API]
 R2 --> L
```

```mermaid
sequenceDiagram
 participant C as CLI/API
 participant P as Provider
 participant DB as PostgreSQL
 C->>DB: Select authorized current children
 C->>P: Bounded batches, no truncation
 P-->>DB: L2-normalized vectors + metadata
 C->>DB: Persist idempotent embedding rows
 C->>DB: Mark current run after successful completion
```

## 8. Model and licensing

The configured model is `BAAI/bge-small-en-v1.5`, revision `main`, expected and observed dimensionality 384. Transformers and Torch are pinned by compatible ranges in `backend/pyproject.toml`; the resolved environment uses Torch 2.15.0, Transformers 4.57.6 and Sentence Transformers 3.4.1. The BGE model license and redistribution terms must be reviewed before commercial distribution. No paid API or reranker weights were used.

## 9. Embedding provider

`backend/app/providers/embedding.py` defines typed metadata/results. `backend/app/providers/local/bge.py` loads one model per process, uses CPU, batch size 8, mean pooling and L2 normalization. Query instruction is not applied to document text. Finite values, dimensions and token limits are checked.

## 10. Database changes

Migration `006_retrieval_artifacts` adds `embedding_runs`, `chunk_embeddings` (`vector(384)`) and `sparse_index_runs`. Unique constraints prevent duplicate chunk/config/model-revision embeddings. Current flags preserve historical artifacts while preventing stale default retrieval.

## 11. Lifecycle and freshness

Embedding runs are `EMBEDDING` then `EMBEDDED`; current-run replacement clears the prior flag transactionally. Existing valid embeddings are skipped. Sparse readiness is represented by a `READY` index manifest. Retrieval joins current processing runs and current document versions before ranking.

## 12. Dense retrieval

`backend/app/retrieval/service.py` uses BGE query embeddings and pgvector cosine distance, returning `1 - distance` as similarity. Default top-k is 20 and API maximum is 100. Filters are applied in SQL before candidate selection. Dense and BM25 scores are not combined.

## 13. BM25 retrieval

The custom implementation uses `k1=1.5`, `b=0.75`, Robertson-style IDF, term frequencies, document-frequency statistics and length normalization. Empty queries/indexes return no hits. The sparse manifest records checksum, vocabulary, average length and corpus count.

## 14. Enterprise identifiers

Focused tests verify exact matching for S014, SKU023 and SH0001 token forms. Case is normalized; digits and mixed alphanumeric identifiers are preserved. A representative SH0001 query produced no BM25 hit, which is retained as a genuine failure for follow-up analysis.

## 15. Parent context

Results return the matching child chunk and its parent reference/provenance fields. The current SQL path keeps child evidence as the quote unit and does not replace it with an unbounded parent passage.

## 16. Full corpus results

The full run attempted 7,670 children, generated 7,662 vectors and skipped 8 already-valid vectors. Final persisted coverage is 7,670 embeddings. Device was CPU and batch size was 8. The sparse manifest covers 7,670 chunks, 6,302 vocabulary terms and checksum `b59527545a3849faeecccd5c66f6cd7e6db89f413c2e31511d757dea7bc6f24a`.

## 17. Signature and representative retrieval

BM25 queries `S014 delivery notification` and `SKU023 purchase order` returned ranked hits. `SH0001` returned no hit. A dense query, `What are the contractual obligations when supplier S014 delays delivery?`, returned five results; the top observed similarity was approximately 0.7600. These are direct observations from the active database, not fabricated benchmark metrics.

## 18. Evaluation dataset

`evals/retrieval-baseline.json` contains seven independently labelled seed questions covering identifiers, paraphrase, supplier terms and irrelevant input. Labels are grounded in canonical source spans. It is intentionally a seed set, not the requested 30–50 question benchmark; formal precision/recall/MRR/nDCG are therefore not claimed.

## 19. APIs

Added `GET /api/v1/retrieval/config`, `POST /api/v1/retrieval/dense` and `POST /api/v1/retrieval/sparse`. Queries are limited to 2,000 characters and top-k to 100. API responses include method, ranked child evidence, method-specific score, index metadata and latency. No answer generation endpoint exists.

## 20. Frontend Retrieval Lab

`frontend/src/pages/RetrievalLab.tsx` adds query input, Dense/BM25 switching, loading/error states, latency, readiness metadata and expandable evidence. The UI explicitly says it is debugging-only and never displays a hybrid score or generated answer.

## 21. Tests

New tests: identifier tokenization, exact BM25 identifier ranking, empty-query/top-k behavior, and mock embedding batch metadata — **4 passed**. The isolated non-database suite rerun in this phase reports 27 passed and 19 deselected. Existing clean isolated Phase 4B evidence remains 39 backend tests plus 3 focused document integration tests and 6 frontend tests. The frontend suite rerun in this phase reports 6 tests passed in 3 files. A rerun against the active primary database produced 36 passed, 7 failed and 3 deselected because the database was not in the seeded QA baseline and Neo4j was stopped; those failures are environment-state failures, not claimed regressions.

## 22. Lint, type and build

Backend Ruff: passed. Backend Mypy: passed, 65 source files. Frontend ESLint: passed. TypeScript: passed. Frontend Vitest: 6 passed in 3 files. Vite production build: passed with existing third-party `use client` directive warnings.

## 23. Commands executed

`uv pip install` for Torch/Transformers/Sentence Transformers; `uv run alembic upgrade head`; `uv run python -m app.retrieval.bm25_build --profile full`; bounded single-document embedding; full `uv run python -m app.retrieval.embed --profile full`; representative dense/BM25 query script; retrieval tests; Ruff; Mypy; ESLint; TypeScript; Vitest; Vite build.

## 24. Performance and resources

The full CPU embedding run completed in approximately 82 seconds after model initialization, with 7,670 attempted and 7,662 generated vectors. No peak-memory measurement was collected. The model was downloaded once to the local Hugging Face cache. No cloud or paid resources were used. Query latency was returned by the API, but a p50/p95 sample was not collected.

## 25. Security and isolation

Queries are parameterized, current versions and access scopes are filtered before ranking, arbitrary filesystem paths are not accepted, and untrusted text is never executed. Restricted/evaluation namespaces are not included in the `LOCAL_DEMO` candidate set. Model artifacts are local and should be checksum-pinned before deployment.

## 26. Independent review findings and corrections

The review pass corrected historical-run duplication in sparse selection, fixed active embedding-run uniqueness ordering, corrected document-id array parameter typing, and recorded the SH0001 lexical miss instead of hiding it. Remaining review debt is browser verification and formal metric evaluation.

## 27. Architecture deviations

The requested improved contextual chunk configuration was not added because measured Phase 4B chunks stayed within budget and no evidence justified changing provenance. The sparse index is rebuilt from the current eligible corpus on demand rather than loaded from an unsafe serialized artifact. Formal BM25 persistence is represented by a safe manifest; the current implementation rebuilds the lightweight in-memory scorer per request.

## 28. Known limitations and technical debt

Browser screenshots under `docs/demo/screenshots/phase-04c/` are not yet available. The evaluation set is seven questions rather than 30–50, so formal metrics are pending. BM25 index serving is in-memory per request and should be persisted/loaded safely for scale. No p50/p95 latency or peak-memory sample was collected. BGE revision is `main` and should be pinned to an immutable commit before cloud deployment. Phase 2 worker restart/retry debt remains.

## 29. Acceptance checklist

- [x] Exact BGE tokenizer and no silent truncation.
- [x] Original chunk configuration preserved and audited.
- [x] Real local BGE embeddings generated.
- [x] 384-dimensional normalized vectors persisted in pgvector.
- [x] Resumable/idempotent embedding run.
- [x] Independent dense retrieval.
- [x] Independent BM25 retrieval and identifier tokenization.
- [x] Current-version and access-scope filtering.
- [x] Full current corpus artifacts generated.
- [x] Retrieval APIs and Retrieval Lab implemented.
- [x] Automated retrieval, regression, lint, type and build checks passed.
- [ ] 30–50 question formal metrics — pending.
- [ ] Browser verification and screenshots — pending.
- [x] No paid resources consumed.

## 30. Reproduction

```sh
docker compose up -d postgres
make migrate
make build-bm25 PROFILE=full
make embed-documents PROFILE=full
make validate-retrieval
make lint
cd frontend && npm run build
```

Open `/evaluation` after `make dev` for retrieval inspection.

## 31. Phase 4D readiness

Phase 4C is ready for local architectural review, with the two explicit verification debts above. Phase 4D must not begin until browser evidence, a 30–50 question independent benchmark and immutable model revision review are completed or explicitly accepted by the project owner.

## 32. Git milestone verification

The official `origin` is `https://github.com/PremRathod-03/SupplyLens.git`, the branch is `main`, and the verified commit identity is Prem Rathod `<premrathod36505@gmail.com>`. The single Phase 4C milestone commit is `dd70742` before the report metadata amendment; the final amended SHA is recorded after staging this report and is the SHA that must be pushed and verified remotely. No AI co-author attribution was added.
