"""Dense and sparse retrieval over current, authorized child evidence."""

from hashlib import sha256
from typing import Any

from sqlalchemy import Connection, text

from app.providers.embedding import EmbeddingProvider
from app.retrieval.bm25 import bm25_cache
from app.retrieval.context import (
    DOCUMENT_CONTEXT_VERSION,
    FINANCIAL_HEADING_EXCLUSION_SQL,
)

_ENTITY_LINKS = " UNION ALL ".join(
    f"SELECT '{entity_type}' AS entity_type,entity_id,document_id FROM document_link_{entity_type}"
    for entity_type in (
        "supplier",
        "product",
        "contract",
        "warehouse",
        "purchase_order",
        "invoice",
        "shipment",
    )
)


def _normalized_filters(filters: dict[str, str] | None) -> dict[str, str]:
    allowed = {"document_id", "supplier_id", "document_type"}
    return {
        key: str(value)
        for key, value in (filters or {}).items()
        if key in allowed and value
    }


def _query_conditions(scope: str, filters: dict[str, str]) -> tuple[list[str], dict[str, Any]]:
    clauses = [
        "c.chunk_type='CHILD'",
        "c.processing_status='CHUNKED'",
        "c.access_scope=:scope",
        "v.access_scope=:scope",
        "v.is_current",
        "p.is_current",
        FINANCIAL_HEADING_EXCLUSION_SQL,
    ]
    params: dict[str, Any] = {"scope": scope}
    for key, column in {
        "document_id": "c.document_id",
        "supplier_id": "v.supplier_id",
        "document_type": "d.document_type",
    }.items():
        if filters.get(key):
            clauses.append(f"{column}=:{key}")
            params[key] = filters[key]
    return clauses, params


def _from_where(clauses: list[str]) -> str:
    return """FROM document_chunks c
      JOIN document_processing_runs p ON p.run_id=c.run_id
      JOIN document_versions v ON v.document_id=c.document_id
      JOIN documents d ON d.document_id=v.document_id
      LEFT JOIN suppliers s ON s.supplier_id=v.supplier_id
      WHERE """ + " AND ".join(clauses)


def _fingerprint(
    db: Connection, scope: str, filters: dict[str, str]
) -> tuple[str, int]:
    clauses, params = _query_conditions(scope, filters)
    statement = text(f"""SELECT md5(coalesce(string_agg(signature, E'\\n' ORDER BY signature),'')) AS fingerprint,
      coalesce(sum(child_count),0) AS child_count
      FROM (
        SELECT concat_ws('|',c.document_id,v.version,p.run_id,p.chunking_config_version,
          v.access_scope,v.source_classification,v.supplier_id,s.name,v.title,d.document_type,
          count(c.chunk_id),md5(string_agg(concat_ws(':',c.chunk_id,c.content_checksum,
            c.section_title,c.clause_id),',' ORDER BY c.sequence,c.chunk_id))) AS signature,
          count(c.chunk_id) AS child_count
        {_from_where(clauses)}
        GROUP BY c.document_id,v.version,p.run_id,p.chunking_config_version,
          v.access_scope,v.source_classification,v.supplier_id,s.name,v.title,d.document_type
      ) active_runs""")
    row = db.execute(statement, params).mappings().one()
    fingerprint = sha256(
        f"{DOCUMENT_CONTEXT_VERSION}:{row['fingerprint']}".encode()
    ).hexdigest()
    return fingerprint, int(row["child_count"])


def _rows(
    db: Connection, scope: str, filters: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    filters = _normalized_filters(filters)
    clauses, params = _query_conditions(scope, filters)
    statement = text(f"""SELECT c.*,v.supplier_id,s.name AS supplier_name,v.title AS document_title,
      v.version AS document_version,v.logical_id AS document_logical_id,
      d.document_type,v.source_classification AS document_classification
      {_from_where(clauses)} ORDER BY c.document_id,c.sequence,c.chunk_id""")
    return [dict(row) for row in db.execute(statement, params).mappings().all()]


def _add_context(
    db: Connection, hits: list[tuple[float, dict[str, Any]]], scope: str
) -> list[dict[str, Any]]:
    if not hits:
        return []
    parent_ids = sorted(
        {str(row["parent_chunk_id"]) for _, row in hits if row.get("parent_chunk_id")}
    )
    parents: dict[str, dict[str, Any]] = {}
    if parent_ids:
        parent_rows = db.execute(text("""SELECT parent.* FROM document_chunks parent
          WHERE parent.chunk_id=ANY(:ids) AND parent.chunk_type='PARENT'
            AND parent.access_scope=:scope AND parent.processing_status='CHUNKED'
            AND EXISTS (SELECT 1 FROM document_chunks child
              JOIN document_processing_runs p ON p.run_id=child.run_id AND p.is_current
              JOIN document_versions v ON v.document_id=child.document_id AND v.is_current
              WHERE child.parent_chunk_id=parent.chunk_id AND child.run_id=parent.run_id
                AND child.document_id=parent.document_id AND child.access_scope=parent.access_scope
                AND child.source_classification=parent.source_classification
                AND v.access_scope=:scope AND child.chunk_type='CHILD')"""), {
                    "ids": parent_ids,
                    "scope": scope,
                }).mappings().all()
        parents = {
            str(parent_row["chunk_id"]): dict(parent_row)
            for parent_row in parent_rows
        }

    document_ids = sorted({str(row["document_id"]) for _, row in hits})
    entity_rows = db.execute(text(f"""SELECT entity_type,entity_id,document_id
      FROM ({_ENTITY_LINKS}) links WHERE document_id=ANY(:ids)
      ORDER BY document_id,entity_type,entity_id"""), {"ids": document_ids}).mappings().all()
    entities: dict[str, list[dict[str, str]]] = {}
    for entity_row in entity_rows:
        entities.setdefault(str(entity_row["document_id"]), []).append(
            {"entity_type": str(entity_row["entity_type"]), "entity_id": str(entity_row["entity_id"])}
        )

    output = []
    for rank, (score, hit_row) in enumerate(hits, start=1):
        chunk = dict(hit_row)
        parent_id = str(chunk["parent_chunk_id"]) if chunk.get("parent_chunk_id") else None
        output.append({
            "rank": rank,
            "score": score,
            "chunk": chunk,
            "parent_context": parents.get(parent_id) if parent_id else None,
            "related_entities": entities.get(str(chunk["document_id"]), []),
        })
    return output


def sparse_search(
    db: Connection,
    query: str,
    top_k: int,
    scope: str,
    filters: dict[str, str] | None = None,
) -> dict[str, Any]:
    normalized = _normalized_filters(filters)
    fingerprint, candidate_count = _fingerprint(db, scope, normalized)
    cached, cache_hit = bm25_cache.get_or_build(
        scope,
        normalized,
        fingerprint,
        lambda: _rows(db, scope, normalized),
    )
    hits = cached.index.search(query, top_k)
    scored = [(hit.score, cached.rows_by_id[hit.chunk_id]) for hit in hits]
    return {
        "method": "BM25",
        "scores": _add_context(db, scored, scope),
        "index": {
            "ready": True,
            "documents": candidate_count,
            "vocabulary": cached.index.vocabulary_size,
            "tokenizer": cached.index.tokenizer_version,
            "k1": cached.index.k1,
            "b": cached.index.b,
            "corpus_version": fingerprint,
            "cache_hit": cache_hit,
        },
    }


def dense_search(
    db: Connection,
    provider: EmbeddingProvider,
    query: str,
    top_k: int,
    scope: str,
    filters: dict[str, str] | None = None,
) -> dict[str, Any]:
    normalized = _normalized_filters(filters)
    clauses, params = _query_conditions(scope, normalized)
    candidates_statement = text(f"SELECT c.chunk_id {_from_where(clauses)}")
    candidate_ids = [str(value) for value in db.execute(candidates_statement, params).scalars()]
    if not candidate_ids:
        return {
            "method": "Dense",
            "scores": [],
            "index": {"ready": False, "documents": 0, "embedding_config": provider.metadata.embedding_config},
        }

    query_embedding = provider.embed_query(query)
    meta = provider.metadata
    values = db.execute(text("""SELECT c.*,v.supplier_id,s.name AS supplier_name,v.title AS document_title,
      v.version AS document_version,v.logical_id AS document_logical_id,
      d.document_type,v.source_classification AS document_classification,
      1 - (e.vector <=> CAST(:query_vector AS vector)) AS similarity
      FROM chunk_embeddings e
      JOIN document_chunks c ON c.chunk_id=e.chunk_id AND c.document_id=e.document_id
      JOIN document_processing_runs p ON p.run_id=c.run_id AND p.is_current
      JOIN document_versions v ON v.document_id=c.document_id AND v.is_current
      JOIN documents d ON d.document_id=v.document_id
      LEFT JOIN suppliers s ON s.supplier_id=v.supplier_id
      WHERE c.chunk_id=ANY(:candidate_ids) AND c.chunk_type='CHILD'
        AND c.access_scope=:scope AND v.access_scope=:scope
        AND e.access_scope=:scope AND e.status='EMBEDDED'
        AND e.chunk_config=:chunk_config AND e.embedding_config=:embedding_config
        AND e.configuration_digest=:configuration_digest AND e.model_revision=:model_revision
        AND e.pooling_strategy=:pooling AND e.normalization=:normalization
        AND e.dimensions=:dimensions
        AND EXISTS (SELECT 1 FROM embedding_runs active
          WHERE active.chunk_config=e.chunk_config
            AND active.embedding_config=e.embedding_config
            AND active.configuration_digest=e.configuration_digest
            AND active.is_current AND active.status='EMBEDDED')
      ORDER BY e.vector <=> CAST(:query_vector AS vector),c.chunk_id
      LIMIT :limit"""), {
        "query_vector": "[" + ",".join(map(str, query_embedding.values)) + "]",
        "candidate_ids": candidate_ids,
        "scope": scope,
        "chunk_config": "parent-child-1.0",
        "embedding_config": meta.embedding_config,
        "configuration_digest": meta.configuration_digest,
        "model_revision": meta.model_revision,
        "pooling": meta.pooling,
        "normalization": meta.normalization,
        "dimensions": meta.dimensions,
        "limit": max(1, min(top_k, 100)),
    }).mappings().all()
    scored = []
    for item in values:
        row = dict(item)
        score = float(row.pop("similarity"))
        scored.append((score, row))
    return {
        "method": "Dense",
        "scores": _add_context(db, scored, scope),
        "index": {
            "ready": bool(values),
            "documents": len(candidate_ids),
            "embedding_config": meta.embedding_config,
            "model": meta.model_name,
            "model_revision": meta.model_revision,
            "pooling": meta.pooling,
            "dimensions": meta.dimensions,
        },
    }
