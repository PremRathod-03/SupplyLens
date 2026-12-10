# Extracted document schema

document_processing_runs stores document version, input checksum, extractor, normalization and chunking versions, status, coverage, warnings, counts, duration, active-run state, and timestamps. extraction_pages stores one-based page number, dimensions, raw text, normalized text, status, and warnings. extraction_blocks stores page and block references, reading order, coordinates, text, and font size. extracted_tables stores table ID, page, bounding box, headers, and rows.

Processing states are EXTRACTING, EXTRACTED, PARTIAL, CHUNKING, CHUNKED, OCR_REQUIRED, and FAILED. Successful runs are selected through the partial unique current-run index. Failed runs do not become current.
