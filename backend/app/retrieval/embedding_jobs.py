"""Resumable embedding jobs with per-batch commits and atomic activation."""

from hashlib import sha256
from math import isclose, isfinite, sqrt
from uuid import uuid4

from sqlalchemy import Engine, text

from app.providers.embedding import EmbeddingProvider
from app.retrieval.context import (
    FINANCIAL_HEADING_EXCLUSION_SQL,
    document_embedding_input,
)


def _validate_vector(values: tuple[float, ...], dimensions: int) -> None:
    if len(values) != dimensions or not all(isfinite(value) for value in values):
        raise ValueError("embedding vector is invalid")
    norm = sqrt(sum(value * value for value in values))
    if not isclose(norm, 1.0, rel_tol=1e-5, abs_tol=1e-5):
        raise ValueError("embedding vector is not L2-normalized")


def embed_chunks(
    engine: Engine,
    provider: EmbeddingProvider,
    scope: str = "LOCAL_DEMO",
    chunk_config: str = "parent-child-1.0",
    document_ids: list[str] | None = None,
) -> dict:
    run_id = uuid4().hex
    meta = provider.metadata
    if not meta.embedding_config or not meta.configuration_digest:
        raise ValueError("embedding provider must declare a stable configuration identity")

    id_clause = " AND c.document_id = ANY(:ids)" if document_ids else ""
    params = {"scope": scope, "ids": document_ids}
    select_chunks = text(f"""SELECT c.chunk_id,c.document_id,c.text,c.access_scope,c.source_classification,
      c.section_title,c.clause_id,v.logical_id AS document_logical_id,v.title AS document_title,
      v.supplier_id,s.name AS supplier_name,d.document_type
      FROM document_chunks c JOIN document_processing_runs p ON p.run_id=c.run_id AND p.is_current
      JOIN document_versions v ON v.document_id=c.document_id AND v.is_current
      JOIN documents d ON d.document_id=v.document_id
      LEFT JOIN suppliers s ON s.supplier_id=v.supplier_id
      WHERE c.chunk_type='CHILD' AND c.processing_status='CHUNKED'
        AND c.access_scope=:scope AND v.access_scope=:scope
        AND {FINANCIAL_HEADING_EXCLUSION_SQL}{id_clause}
      ORDER BY c.document_id,c.sequence,c.chunk_id""")
    with engine.connect() as db:
        rows = list(db.execute(select_chunks, params).mappings().all())

    with engine.begin() as db:
        db.execute(text("""INSERT INTO embedding_runs
          (run_id,chunk_config,embedding_config,model_name,model_revision,tokenizer_revision,
           dimensions,normalization,pooling_strategy,query_instruction,input_token_limit,
           configuration_digest,device,status,attempted)
          VALUES (:run,:chunk_config,:embedding_config,:model,:revision,:tokenizer_revision,
           :dimensions,:normalization,:pooling,:instruction,:input_limit,:config_digest,
           :device,'EMBEDDING',:attempted)"""), {
            "run": run_id,
            "chunk_config": chunk_config,
            "embedding_config": meta.embedding_config,
            "model": meta.model_name,
            "revision": meta.model_revision,
            "tokenizer_revision": meta.tokenizer_revision,
            "dimensions": meta.dimensions,
            "normalization": meta.normalization,
            "pooling": meta.pooling,
            "instruction": meta.query_instruction,
            "input_limit": meta.max_tokens,
            "config_digest": meta.configuration_digest,
            "device": meta.device,
            "attempted": len(rows),
        })

    pending = []
    skipped = 0
    for row in rows:
        input_text = document_embedding_input(dict(row))
        digest = sha256(input_text.encode()).hexdigest()
        with engine.connect() as db:
            exists = db.execute(text("""SELECT 1 FROM chunk_embeddings
              WHERE chunk_id=:chunk_id AND chunk_config=:chunk_config
                AND embedding_config=:embedding_config AND input_digest=:digest
                AND configuration_digest=:config_digest AND status='EMBEDDED'"""), {
                    "chunk_id": row["chunk_id"],
                    "chunk_config": chunk_config,
                    "embedding_config": meta.embedding_config,
                    "digest": digest,
                    "config_digest": meta.configuration_digest,
                }).first()
        if exists:
            skipped += 1
        else:
            pending.append((row, digest, input_text))

    embedded = 0
    try:
        for offset in range(0, len(pending), 8):
            batch = pending[offset : offset + 8]
            results = provider.embed_documents([item[2] for item in batch])
            if len(results) != len(batch):
                raise ValueError("embedding provider returned an incomplete batch")
            with engine.begin() as db:
                for (row, digest, _input_text), result in zip(
                    batch, results, strict=True
                ):
                    _validate_vector(result.values, meta.dimensions)
                    if result.metadata.configuration_digest != meta.configuration_digest:
                        raise ValueError("embedding result configuration identity mismatch")
                    persisted = db.execute(text("""INSERT INTO chunk_embeddings
                      (embedding_id,chunk_id,document_id,run_id,chunk_config,embedding_config,
                       model_name,model_revision,tokenizer_revision,dimensions,normalization,
                       pooling_strategy,query_instruction,input_token_limit,configuration_digest,
                       input_digest,vector,access_scope,source_classification,status)
                      VALUES (:id,:chunk,:doc,:run,:chunk_config,:embedding_config,
                       :model,:revision,:tokenizer_revision,:dimensions,:normalization,
                       :pooling,:instruction,:input_limit,:config_digest,:digest,
                       CAST(:vector AS vector),:scope,:source,'EMBEDDED')
                      ON CONFLICT(chunk_id,chunk_config,embedding_config) DO UPDATE SET
                        document_id=EXCLUDED.document_id,run_id=EXCLUDED.run_id,
                        model_name=EXCLUDED.model_name,model_revision=EXCLUDED.model_revision,
                        tokenizer_revision=EXCLUDED.tokenizer_revision,
                        dimensions=EXCLUDED.dimensions,normalization=EXCLUDED.normalization,
                        pooling_strategy=EXCLUDED.pooling_strategy,
                        query_instruction=EXCLUDED.query_instruction,
                        input_token_limit=EXCLUDED.input_token_limit,
                        input_digest=EXCLUDED.input_digest,vector=EXCLUDED.vector,
                        access_scope=EXCLUDED.access_scope,
                        source_classification=EXCLUDED.source_classification,
                        status='EMBEDDED'
                      WHERE chunk_embeddings.configuration_digest=EXCLUDED.configuration_digest"""), {
                        "id": uuid4().hex,
                        "chunk": row["chunk_id"],
                        "doc": row["document_id"],
                        "run": run_id,
                        "chunk_config": chunk_config,
                        "embedding_config": meta.embedding_config,
                        "model": meta.model_name,
                        "revision": meta.model_revision,
                        "tokenizer_revision": meta.tokenizer_revision,
                        "dimensions": meta.dimensions,
                        "normalization": meta.normalization,
                        "pooling": meta.pooling,
                        "instruction": meta.query_instruction,
                        "input_limit": meta.max_tokens,
                        "config_digest": meta.configuration_digest,
                        "digest": digest,
                        "vector": "[" + ",".join(map(str, result.values)) + "]",
                        "scope": row["access_scope"],
                        "source": row["source_classification"],
                    })
                    if persisted.rowcount != 1:
                        raise ValueError(
                            "existing embedding configuration digest does not match provider"
                        )
            embedded += len(batch)

        complete_corpus = document_ids is None and bool(rows) and embedded + skipped == len(rows)
        with engine.begin() as db:
            if complete_corpus:
                db.execute(text("""UPDATE embedding_runs SET is_current=false
                  WHERE chunk_config=:chunk_config AND is_current"""), {
                    "chunk_config": chunk_config,
                })
            db.execute(text("""UPDATE embedding_runs SET
              status=:status,embedded=:embedded,skipped=:skipped,completed_at=now(),
              is_current=:is_current WHERE run_id=:run"""), {
                "status": "EMBEDDED" if complete_corpus else "PARTIAL",
                "embedded": embedded,
                "skipped": skipped,
                "is_current": complete_corpus,
                "run": run_id,
            })
    except Exception as exc:
        with engine.begin() as db:
            db.execute(text("""UPDATE embedding_runs SET status='FAILED',failed=attempted-:done,
              error=:error,completed_at=now(),is_current=false WHERE run_id=:run"""), {
                "done": embedded + skipped,
                "error": type(exc).__name__,
                "run": run_id,
            })
        raise

    return {
        "run_id": run_id,
        "attempted": len(rows),
        "embedded": embedded,
        "skipped": skipped,
        "model": meta.model_name,
        "revision": meta.model_revision,
        "embedding_config": meta.embedding_config,
        "pooling": meta.pooling,
        "dimensions": meta.dimensions,
        "device": meta.device,
        "activated": complete_corpus,
    }
