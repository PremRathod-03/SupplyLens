# Phase 4C workflows

1. Start PostgreSQL and run `make migrate`.
2. Build the sparse manifest with `make build-bm25 PROFILE=full`.
3. Generate embeddings with `make embed-documents PROFILE=full` (CPU-first; resumable).
4. Run `make validate-retrieval` and open `/evaluation`.
5. Select Dense or BM25, enter `S014 delivery notification`, and expand evidence.

The Evaluation Lab is a retrieval debugging surface only. It does not provide a combined score or generated answer.
