# SupplyLens AI — Phase 4B Implementation Report

## 1. Executive summary

Phase 4B adds local PDF extraction, conservative normalization, page and block provenance, deterministic table candidates, section and clause recognition, versioned processing runs, parent-child chunking, processing APIs, and extraction/chunk inspection UI. The development corpus and full 1,030-document baseline both processed successfully. No OCR, embeddings, retrieval, reranking, graph retrieval, or LLM generation was implemented.

## 2. Repository inspection findings

The approved Phase 4A repository was inspected at /Users/premrathod/Documents/Projects/supplylens-ai. The Phase 4A generator, storage provider, document metadata, manifests, APIs, Documents workspace, and existing reports were preserved. Migration 004 was extended through migration 005. The canonical dataset checksum remains e1a992d108761c28bd3a9b7494a3a34af012a9dad4f8bfc9e85cc5162b028ee7.

## 3. Targeted Phase 4A verification

Focused PostgreSQL checks verified identical retry, conflicting bytes, valid consecutive version creation, historical version count, storage failure job recording, metadata/entity persistence, and restricted unauthenticated upload behavior. The observed result was first upload duplicate false, identical retry true, conflicting version HTTP code 409, second version created, two historical versions preserved, and failed/rejected jobs recorded. Upload without the development administrative token returned HTTP 403. Baseline document listing excludes non-baseline scopes.

Evaluation fixtures are separated in documents-evaluation.json. The manifest contains 10 categories and generated fixture files are present under the ignored evaluation storage directory. They are not ingested into the ordinary baseline library.

## 4. Reconciled test counts

The clean isolated backend command used the selection marker not document_integration and passed 39 tests with 3 deselected. The 3 deselected tests require the processed full corpus and were run separately against the active database, where all 3 passed. The 39 include the earlier 16 PostgreSQL integration tests. The earlier Phase 4A report counted 34 before the five new document unit tests were added. The non-integration count changed accordingly.

## 5. Architecture

Mermaid architecture flow is canonical PDF bytes to PyMuPDF extraction to raw pages and blocks, conservative normalization, section/clause identification, parent-child chunking, and PostgreSQL processing results. Table candidates flow from extraction into PostgreSQL. APIs expose only authorized document-version-scoped results.

## 6. Extraction provider design

backend/app/providers/extraction.py defines typed extracted blocks, pages, results, and a provider protocol. backend/app/providers/local/pymupdf_extractor.py verifies SHA-256 before opening bytes, extracts one-based pages, dimensions, native text, text blocks, coordinates, font sizes, deterministic reading order, warnings, table candidates, and duration. Provider-specific PDF objects do not cross the shared dataclass boundary.

## 7. PyMuPDF implementation and licensing

PyMuPDF 2.2 is pinned through the backend dependency lock. The local provider uses pymupdf bindings and does not call Azure. PyMuPDF licensing, including the AGPL/commercial licensing implications, must be reviewed before public or commercial distribution. No embedding or reranking model weights were downloaded.

## 8. Reading order and normalization

Blocks are sorted by rounded vertical then horizontal coordinates and retain original block indices and bounding boxes. Normalization applies Unicode NFKC, line-ending and whitespace normalization, removal of known generated header/footer lines, paragraph boundaries, and conservative line-break hyphen repair. Raw page text remains persisted separately. Supplier IDs, SKUs, dates, monetary strings and clause numbering remain in normalized text.

## 9. Sections, clauses and tables

Numbered headings and generated template headings create section records. Contract clauses retain identifiers such as 2 and 4. Purchase order and invoice line tables are detected using PyMuPDF table support when available and a deterministic text-table fallback for the generated ReportLab template. The fallback retains line reference, product, quantity and amount strings without silently querying PostgreSQL to fill missing content.

## 10. Parent-child chunking algorithm

Sections are chunked independently. Parent chunks are bounded at 1,200 provisional whitespace tokens. Child chunks use a 500-token maximum and 60-token overlap step. Paragraph and section boundaries are preferred. Every child has one parent, a page range, raw references, section and clause metadata, and a content digest. Short sections are not padded.

## 11. Tokenizer and budget policy

The tokenizer identity is provisional-whitespace-v1. Counts are estimates and are explicitly labelled ESTIMATE. The active child distribution has minimum 2, median 9, mean 17.48, p95 66, maximum 98, and zero records above the 500-token maximum. Exact BGE tokenizer validation is a Phase 4C prerequisite.

## 12. Metadata schema and migration

Migration 005 adds document_processing_runs, extraction_pages, extraction_blocks, extracted_tables, and document_chunks. Processing runs store input checksum, extractor/normalization/chunking versions, status, coverage, counts, warnings, duration, timestamps, and current-run state. Chunks store parent relationship, document version, section, clause, text, token policy, pages, source references, table references, scope, provenance, and checksums. No embedding vector is stored.

## 13. Deterministic identities and reprocessing

Run IDs are unique processing attempts. Chunk IDs include immutable document version, extractor version, chunking configuration, sequence, and content digest. A reprocessing defect was found when an extractor change collided with historical chunk IDs. It was corrected by including extractor version in parent and child identity inputs. Historical runs remain persisted, and only the latest successful run is current. Failed runs do not replace a successful current run.

## 14. Processing lifecycle

Processing records EXTRACTING, EXTRACTED or PARTIAL, CHUNKING, CHUNKED, OCR_REQUIRED page states, and FAILED. The processing command is sequential and bounded. Repeating the same configuration returns duplicate true without creating another run. The Documents API exposes processing history, extraction pages/tables, paginated chunks, and an administrative process trigger.

## 15. Corpus processing results

| Profile | Attempted | CHUNKED | Failed |
|---|---:|---:|---:|
| Development | 30 | 30 | 0 |
| Full baseline | 1,030 | 1,030 | 0 |

The active full run contains 1,030 documents, 1,060 pages, 46,320 blocks, 1,000 tables, 7,670 parents, and 7,670 children. There are zero orphan children and zero active children over 500 provisional tokens. Historical failed runs from corrected reprocessing attempts remain visible in processing history and do not become current.

## 16. Signature scenario evidence

The S014 contract is accessible through the Documents workspace and its extracted pages include the delay-notification language from the stored PDF. Focused tests verified the normalized supporting text, one-based page number, document ID, and child chunk ID. The browser screenshot is docs/demo/screenshots/phase-04b/signature-s014-extraction.png. S021 and associated business documents remain generated and processed under the same pipeline.

## 17. Evaluation fixtures

The Phase 4A evaluation manifest remains isolated and contains expired, superseded, conflicting, discrepancy, duplicate, ambiguity, irrelevant, prompt-injection, and malformed categories. No evaluation records were inserted into canonical business tables or ordinary baseline listing scope. Evaluation processing is available through the same scoped metadata design but was not mixed into the full baseline run.

## 18. API changes

Existing document list and detail responses now disclose active processing status, extraction coverage, parent count, child count, warnings, and completion time where available. New operations are GET document processing history, GET page-level extraction and tables, GET paginated chunks, and POST administrative document processing. All APIs resolve through document IDs and inherited access scope. No semantic search endpoint was added.

## 19. Frontend changes

The Documents detail screen now displays extraction coverage, processing state, normalized page text, warnings, detected table headers and rows, parent/child chunks, section, clause, page range, parent ID, and provisional token counts. The original PDF link, provenance, related-record links, and version history remain available. Copilot and Evaluation Lab remain planned.

## 20. Browser verification

Headless Chrome verified overview, document library, document detail, extracted content, table display, chunks, S014 contract text, original PDF access, mobile layout, and tablet overflow. Tablet document-library width reported no horizontal overflow. Screenshots are:

- docs/demo/screenshots/phase-04b/overview.png
- docs/demo/screenshots/phase-04b/document-library.png
- docs/demo/screenshots/phase-04b/document-extraction-chunks.png
- docs/demo/screenshots/phase-04b/signature-s014-extraction.png
- docs/demo/screenshots/phase-04b/document-library-mobile.png

## 21. Access scope and security

Extraction and chunk queries first resolve the authorized document record and inherit the source document scope and classification. Baseline local content is readable. Restricted upload operations remain fail-closed. PDF bytes are never executed. Extracted document content is treated as untrusted evidence. No prompt-injection text is interpreted as application instructions.

## 22. Performance and resource observations

The development processing run completed 30 documents in 3.66 seconds. The corrected full run completed 1,030 documents in 87.5 seconds. The measured full run reported approximately 444 MiB maximum resident size. Processing is sequential and does not load all PDF bytes simultaneously. The large peak memory observation is recorded as technical debt for later optimization. No paid resources were used.

## 23. Dependencies

PyMuPDF 2.2 was added for local extraction. ReportLab, pypdf, multipart support, and ReportLab type stubs remain from Phase 4A. PyMuPDF licensing requires AGPL/commercial review before public or commercial distribution. No cloud provider, embedding model, or commercial AI API was used.

## 24. Files created and modified

Created extraction provider modules, PyMuPDF adapter, normalization, sections, tables, chunking, processing, processing CLI, migration 005, focused processing tests, extraction/chunk frontend panels, architecture/data/demo documentation, screenshots, and this report. Modified document APIs, Makefile, frontend styling, README, PROJECT_SPEC, PROJECT_STATUS, CHANGELOG, and locked dependencies. Previous reports and Phase 4A artifacts were preserved.

## 25. Actual commands executed

Commands included PyMuPDF dependency installation, Alembic migration 005, development processing, full processing, active metrics SQL queries, focused ingestion guarantee script, document integration tests, clean isolated backend regression, Ruff, Mypy, frontend ESLint, TypeScript, Vitest, Vite build, local API checks, and headless Chrome verification.

## 26. Individual new test results

- Development manifest and PDF validation tests passed.
- Content-addressed storage, checksum, traversal and invalid upload tests passed.
- Active-run parent-child integrity test passed.
- S014 clause provenance test passed.
- Same-configuration processing idempotency test passed.
- Focused processed-corpus result was 3 passed and 39 deselected.

## 27. Regression results

Clean isolated backend regression passed 39 tests with 3 document-integration tests deselected. The 16 existing PostgreSQL integration tests were included. Focused document integration passed 3 tests. Frontend passed 6 tests in 3 files. Ruff, Mypy, ESLint, and TypeScript passed. Vite production build passed with existing third-party use-client directive warnings. Starlette and PyMuPDF binding deprecation warnings remain.

## 28. Independent review findings and corrections

Review corrected chunk identity collisions across extractor versions, a missing table fallback when PyMuPDF returned an empty table collection, frontend mock compatibility for absent extraction/table arrays, and a duplicate React key warning. Review confirmed page references are one-based, chunks have no active orphans, canonical records were not mutated by extraction, and no fake retrieval or indexing state is shown.

## 29. Architecture deviations

Table detection uses a deterministic template-aware fallback because the generated ReportLab PDFs do not expose native table structures consistently. Token counts use a documented provisional tokenizer. Processing is sequential to respect laptop resource limits. Evaluation fixture processing remains isolated rather than part of baseline acceptance.

## 30. Known limitations and technical debt

OCR is not implemented. Complex layouts beyond the generated single-column templates are not claimed. The full pass recorded approximately 444 MiB peak memory and should be optimized before larger corpora. The PyMuPDF API emits a binding deprecation warning in the installed package family, although the provider uses the current pymupdf import. Exact BGE tokenizer validation, retrieval indexing, and embedding work are deferred to Phase 4C. Phase 2 worker process-kill/restart and terminal retry-exhaustion checks remain cloud gates.

## 31. Acceptance checklist

- [x] Targeted Phase 4A ingestion guarantees executed.
- [x] Test-count discrepancy reconciled.
- [x] Local PDF extraction works.
- [x] Raw and normalized text persisted.
- [x] Page/block provenance persisted.
- [x] Contract sections and clauses preserved.
- [x] Purchase order and invoice table candidates persisted.
- [x] Unsupported OCR-required state is explicit.
- [x] Parent-child chunks generated with valid relationships.
- [x] Chunk budget policy measured and respected.
- [x] Deterministic IDs include processing configuration.
- [x] Processing results and history persisted.
- [x] Reprocessing is idempotent and historical.
- [x] Access scope and evaluation isolation preserved.
- [x] Signature clause evidence verified.
- [x] Development and full corpus processing completed.
- [x] Documents workspace displays extraction and chunks.
- [x] Backend and frontend tests pass.
- [x] Lint, type checks and production build pass.
- [x] Browser verification and screenshots completed.
- [x] No paid resources used.
- [ ] Phase 4C readiness deferred until explicit authorization.

## 32. Reproduction

docker compose up -d --wait postgres
make migrate
make seed
make generate-documents PROFILE=dev
make ingest-documents PROFILE=dev
make process-documents PROFILE=dev
make validate-chunks PROFILE=dev
make dev

For full acceptance, use PROFILE=full for generation, ingestion and processing. Run the clean isolated backend suite with a QA database and run the focused document integration marker against the processed corpus. Open /documents and follow docs/demo/phase-04b-workflows.md.

## 33. Phase 4C readiness

Phase 4B is ready for local architectural review. Phase 4C remains unopened. The next assignment may introduce exact embedding-tokenizer validation, embeddings, and retrieval only after explicit authorization.
