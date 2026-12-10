# Embedding provider

Phase 4C adds a typed `EmbeddingProvider` boundary and a lazy `BGEEmbeddingProvider`. The adapter loads `BAAI/bge-small-en-v1.5` once per worker, uses CPU by default, batches at eight items, applies the BGE query instruction only to queries, mean-pools the final hidden state and L2-normalizes vectors. Inputs are tokenized without truncation; over-limit inputs fail loudly. Model revision is configurable and persisted with every run.
