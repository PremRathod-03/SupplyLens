# Retrieval artifact schema

Migration `006_retrieval_artifacts` adds `embedding_runs`, `chunk_embeddings` with `vector(384)`, and `sparse_index_runs`. Unique keys prevent duplicate embeddings for a chunk/configuration/model revision. Current-run flags make freshness explicit; historical artifacts remain available for controlled reproduction.
