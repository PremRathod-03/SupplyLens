"""Retrieval inspection API."""
# ruff: noqa: E701,E702
from threading import Lock
from time import perf_counter

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.providers.local.bge import (
    EMBEDDING_CONFIG,
    MODEL_NAME,
    MODEL_REVISION,
    BGEEmbeddingProvider,
)
from app.providers.local.bge_reranker import (
    MODEL_NAME as RERANKER_MODEL_NAME,
)
from app.providers.local.bge_reranker import (
    MODEL_REVISION as RERANKER_MODEL_REVISION,
)
from app.providers.local.bge_reranker import (
    BGEReranker,
)
from app.retrieval.context import FINANCIAL_HEADING_EXCLUSION_SQL
from app.retrieval.hybrid import (
    BM25_CANDIDATE_LIMIT,
    DENSE_CANDIDATE_LIMIT,
    hybrid_search,
)
from app.retrieval.service import dense_search, sparse_search

router = APIRouter(prefix="/api/v1/retrieval", tags=["retrieval"])
_provider: BGEEmbeddingProvider | None = None
_reranker: BGEReranker | None = None
_reranker_lock = Lock()

class RetrievalQuery(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=20, ge=1, le=100)
    document_type: str | None = None
    supplier_id: str | None = None
    document_id: str | None = None

def _scope(request: Request) -> str: return "LOCAL_DEMO"

def _get_reranker() -> BGEReranker:
    global _reranker
    if _reranker is None:
        with _reranker_lock:
            if _reranker is None:
                _reranker = BGEReranker(device="cpu", batch_size=2)
    return _reranker

@router.get("/config")
def config(request: Request):
    with request.app.state.db.sql.connect() as db:
        eligible = db.execute(text(f"""SELECT count(*) FROM document_chunks c
          JOIN document_processing_runs p ON p.run_id=c.run_id AND p.is_current
          JOIN document_versions v ON v.document_id=c.document_id AND v.is_current
          JOIN documents d ON d.document_id=v.document_id
          WHERE c.chunk_type='CHILD' AND c.access_scope='LOCAL_DEMO' AND v.access_scope='LOCAL_DEMO'
            AND {FINANCIAL_HEADING_EXCLUSION_SQL}""")).scalar_one()
        embedded = db.execute(text(f"""SELECT count(*) FROM chunk_embeddings e
          JOIN document_chunks c ON c.chunk_id=e.chunk_id AND c.document_id=e.document_id
          JOIN document_processing_runs p ON p.run_id=c.run_id AND p.is_current
          JOIN document_versions v ON v.document_id=c.document_id AND v.is_current
          JOIN documents d ON d.document_id=v.document_id
          WHERE e.status='EMBEDDED' AND e.access_scope='LOCAL_DEMO' AND v.access_scope='LOCAL_DEMO'
            AND e.embedding_config=:config AND e.chunk_config='parent-child-1.0'
            AND {FINANCIAL_HEADING_EXCLUSION_SQL}
            AND EXISTS (SELECT 1 FROM embedding_runs r WHERE r.embedding_config=e.embedding_config
              AND r.chunk_config=e.chunk_config AND r.is_current AND r.status='EMBEDDED')"""), {"config": EMBEDDING_CONFIG}).scalar_one()
    return {
        "dense": {
            "model": MODEL_NAME,
            "model_revision": MODEL_REVISION,
            "embedding_config": EMBEDDING_CONFIG,
            "dimensions": 384,
            "pooling": "cls",
            "normalization": "l2",
            "eligible_chunks": eligible,
            "embedded_chunks": embedded,
            "status": "READY" if eligible and embedded == eligible else "EMBEDDING_PENDING",
        },
        "sparse": {
            "algorithm": "BM25",
            "k1": 1.5,
            "b": 0.75,
            "tokenizer": "enterprise-identifier-v1",
            "eligible_chunks": eligible,
            "status": "READY" if eligible else "EMPTY",
        },
        "hybrid": {
            "rrf": {
                "status": "AVAILABLE",
                "dense_candidates": DENSE_CANDIDATE_LIMIT,
                "bm25_candidates": BM25_CANDIDATE_LIMIT,
                "rrf_k": 60,
                "fused_candidates": 15,
            },
            "cross_encoder": {
                "model": RERANKER_MODEL_NAME,
                "model_revision": RERANKER_MODEL_REVISION,
                "status": "LAZY_CPU",
                "score_type": "raw_relevance_logit",
            },
        },
    }

@router.post("/dense")
def dense(body: RetrievalQuery, request: Request):
    global _provider
    if _provider is None: _provider = BGEEmbeddingProvider()
    started = perf_counter()
    try:
        with request.app.state.db.sql.connect() as db:
            result = dense_search(db, _provider, body.query, body.top_k, _scope(request), body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (RuntimeError, OSError) as exc:
        raise HTTPException(503, "Dense index is unavailable") from exc
    result["latency_ms"] = round((perf_counter()-started)*1000, 2); return result

@router.post("/sparse")
def sparse(body: RetrievalQuery, request: Request):
    started = perf_counter()
    with request.app.state.db.sql.connect() as db:
        result = sparse_search(db, body.query, body.top_k, _scope(request), body.model_dump(exclude_none=True))
    result["latency_ms"] = round((perf_counter()-started)*1000, 2); return result


def _hybrid(body: RetrievalQuery, request: Request, *, rerank: bool):
    global _provider
    if _provider is None:
        _provider = BGEEmbeddingProvider(device="cpu")

    filters = body.model_dump(exclude={"query", "top_k"}, exclude_none=True)

    def run_dense():
        with request.app.state.db.sql.connect() as db:
            return dense_search(
                db,
                _provider,
                body.query,
                DENSE_CANDIDATE_LIMIT,
                _scope(request),
                filters,
            )

    def run_bm25():
        with request.app.state.db.sql.connect() as db:
            return sparse_search(
                db,
                body.query,
                BM25_CANDIDATE_LIMIT,
                _scope(request),
                filters,
            )

    try:
        return hybrid_search(
            query=body.query,
            dense_call=run_dense,
            bm25_call=run_bm25,
            reranker=_reranker,
            reranker_factory=_get_reranker if rerank else None,
            use_reranker=rerank,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (RuntimeError, OSError) as exc:
        raise HTTPException(503, "Hybrid retrieval is unavailable") from exc


@router.post("/rrf")
def rrf(body: RetrievalQuery, request: Request):
    return _hybrid(body, request, rerank=False)


@router.post("/reranked")
def reranked(body: RetrievalQuery, request: Request):
    return _hybrid(body, request, rerank=True)
