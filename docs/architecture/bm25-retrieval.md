# BM25 retrieval

The sparse implementation uses BM25 with `k1=1.5` and `b=0.75`. Tokens preserve mixed alphanumeric identifiers (`S014`, `SKU023`, `SH0001`), numeric values and words, with case-folding and punctuation boundaries. The persisted manifest records corpus checksum, tokenizer version, document count, average length and vocabulary size. Hybrid fusion is intentionally absent.
