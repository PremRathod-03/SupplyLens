# Phase 4C chunk audit

The approved Phase 4B active corpus contains 7,670 children. Its measured distribution was min 2, median 9, mean 17.48, p95 66 and max 98 provisional whitespace tokens. The dominant short examples are generated heading/label clauses and compact table rows; they are semantically complete rather than silently padded. No second contextual chunk configuration was introduced because the active corpus remains below the 500-token budget and signature clause provenance is preserved. Exact model-token validation is now enforced at embedding time.
