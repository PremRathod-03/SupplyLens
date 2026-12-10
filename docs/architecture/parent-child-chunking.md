# Phase 4B parent-child chunking

Sections are retained as logical units. Parents are bounded at 1,200 provisional whitespace tokens. Children use a 500-token maximum and 60-token overlap step, with section headings and clause identifiers preserved. Short sections remain short. Every child stores exactly one parent ID, page range, source references, content digest, tokenizer identity, and estimate accuracy marker.

The current tokenizer is provisional-whitespace-v1. Token counts are estimates and must be recalculated against the pinned BGE tokenizer before Phase 4C embedding work. Chunk identities include document version, extractor version, chunking configuration, sequence, and content digest. Reprocessing with a changed extractor version creates a new run and new IDs while retaining historical runs.
