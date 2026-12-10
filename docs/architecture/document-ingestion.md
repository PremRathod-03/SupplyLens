# Phase 4A document ingestion architecture

~~~mermaid
flowchart LR
  C[Canonical PostgreSQL snapshot] --> G[Deterministic ReportLab generator]
  G --> M[Corpus manifest]
  G --> S[Content-addressed local storage]
  M --> I[Idempotent ingestion service]
  I --> V[PDF validation]
  V --> P[(PostgreSQL document metadata)]
  P --> A[Document API]
  A --> U[Documents workspace]
~~~

The generator reads a repeatable read-only PostgreSQL snapshot and writes stable logical identifiers, source digests, binary checksums, page counts, entity links, and manifests. The local provider stores objects by SHA-256 under data/storage/documents/<prefix>/<checksum>. PostgreSQL and filesystem writes do not share a distributed transaction. The service writes a job, validates the bytes, writes the object atomically, persists metadata and links, and records a failed or rejected job when a later step fails.

Documents reach READY_FOR_EXTRACTION after structural validation and durable storage. No extraction, OCR, indexing, embeddings, semantic search, or LLM processing is performed in Phase 4A.
