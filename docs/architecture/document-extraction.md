# Phase 4B document extraction

The extraction provider protocol accepts verified PDF bytes and returns typed pages, blocks, coordinates, reading order, table candidates, warnings, coverage, and duration. The local PyMuPDF implementation owns PDF objects and exposes only domain dataclasses. It uses one-based page numbers, preserves raw native text, sorts blocks by vertical then horizontal position, records bounding boxes and font size, and marks image-only pages OCR_REQUIRED. The deterministic ReportLab templates use a text-table fallback when native PyMuPDF table detection does not identify a table.

~~~mermaid
flowchart LR
  PDF[Verified PDF bytes] --> E[PyMuPDF extractor]
  E --> P[Page text and blocks]
  E --> T[Table candidates]
  P --> N[Conservative normalization]
  N --> S[Section and clause identification]
  S --> C[Parent-child chunking]
  P --> DB[(PostgreSQL processing results)]
  T --> DB
  C --> DB
~~~

No OCR, external document service, embeddings, retrieval, or LLM processing is invoked.
