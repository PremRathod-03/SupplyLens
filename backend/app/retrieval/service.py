"""Independent dense and sparse retrieval over authorized child chunks."""
# ruff: noqa: E701,E702
from dataclasses import asdict
from typing import Any

from sqlalchemy import Connection, text

from app.providers.embedding import EmbeddingProvider
from app.retrieval.bm25 import BM25Index


def _rows(db: Connection, scope: str, filters: dict[str, str] | None = None) -> list[dict[str, Any]]:
    clauses = ["c.chunk_type='CHILD'", "c.access_scope=:scope", "c.processing_status='CHUNKED'"]
    params: dict[str, Any] = {"scope": scope}
    for key, column in {"document_id":"c.document_id", "supplier_id":"v.supplier_id", "document_type":"d.document_type"}.items():
        if filters and filters.get(key): clauses.append(f"{column}=:{key}"); params[key] = filters[key]
    q = f"""SELECT c.*, v.supplier_id, d.document_type FROM document_chunks c
      JOIN document_processing_runs p ON p.run_id=c.run_id AND p.is_current
      JOIN document_versions v ON v.document_id=c.document_id JOIN documents d ON d.document_id=v.document_id
      WHERE {' AND '.join(clauses)} AND v.is_current"""
    return [dict(x) for x in db.execute(text(q), params).mappings().all()]

def sparse_search(db: Connection, query: str, top_k: int, scope: str, filters: dict[str, str] | None = None) -> dict[str, Any]:
    rows = _rows(db, scope, filters)
    index = BM25Index([(str(r["chunk_id"]), str(r["text"])) for r in rows])
    hits = index.search(query, top_k)
    by_id = {str(r["chunk_id"]): r for r in rows}
    return {"method":"BM25", "scores": [{**asdict(h), "chunk": by_id[h.chunk_id]} for h in hits], "index": {"documents": len(rows), "vocabulary": index.vocabulary_size, "tokenizer": index.tokenizer_version, "k1": index.k1, "b": index.b}}

def dense_search(db: Connection, provider: EmbeddingProvider, query: str, top_k: int, scope: str, filters: dict[str, str] | None = None) -> dict[str, Any]:
    result = provider.embed_query(query)
    rows = _rows(db, scope, filters)
    if not rows: return {"method":"Dense", "scores": [], "index": {"documents": 0, "model": provider.metadata.model_name}}
    ids = [str(r["chunk_id"]) for r in rows]
    embeddings = db.execute(text("SELECT chunk_id, vector::text AS vector FROM chunk_embeddings WHERE chunk_id = ANY(:ids) AND status='EMBEDDED' AND access_scope=:scope"), {"ids": ids, "scope": scope}).mappings().all()
    # pgvector cosine distance is transformed to similarity; candidate filtering happens before ranking.
    values = db.execute(text("""SELECT c.*, 1 - (e.vector <=> CAST(:query AS vector)) AS similarity
      FROM chunk_embeddings e JOIN document_chunks c ON c.chunk_id=e.chunk_id
      JOIN document_processing_runs p ON p.run_id=c.run_id AND p.is_current
      JOIN document_versions v ON v.document_id=c.document_id
      WHERE e.status='EMBEDDED' AND e.access_scope=:scope AND c.chunk_type='CHILD' AND v.is_current
      ORDER BY e.vector <=> CAST(:query AS vector) LIMIT :limit"""), {"query": "[" + ",".join(map(str,result.values)) + "]", "scope": scope, "limit": max(1,min(top_k,100))}).mappings().all()
    return {"method":"Dense", "scores": [dict(x) for x in values], "index": {"documents": len(embeddings), "model": provider.metadata.model_name, "dimensions": provider.metadata.dimensions}}
