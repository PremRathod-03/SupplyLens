"""Retrieval inspection API."""
# ruff: noqa: E701,E702
from time import perf_counter

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.providers.local.bge import BGEEmbeddingProvider
from app.retrieval.service import dense_search, sparse_search

router = APIRouter(prefix="/api/v1/retrieval", tags=["retrieval"])
_provider: BGEEmbeddingProvider | None = None

class RetrievalQuery(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=20, ge=1, le=100)
    document_type: str | None = None
    supplier_id: str | None = None
    document_id: str | None = None

def _scope(request: Request) -> str: return "LOCAL_DEMO"

@router.get("/config")
def config(request: Request):
    return {"dense": {"model":"BAAI/bge-small-en-v1.5","dimensions":384,"status":"AVAILABLE"}, "sparse":{"algorithm":"BM25","k1":1.5,"b":0.75,"tokenizer":"enterprise-identifier-v1"},"hybrid":False}

@router.post("/dense")
def dense(body: RetrievalQuery, request: Request):
    global _provider
    if _provider is None: _provider = BGEEmbeddingProvider()
    started = perf_counter()
    try:
        with request.app.state.db.sql.connect() as db:
            result = dense_search(db, _provider, body.query, body.top_k, _scope(request), body.model_dump(exclude_none=True))
    except RuntimeError as exc: raise HTTPException(503, "Dense index is unavailable") from exc
    result["latency_ms"] = round((perf_counter()-started)*1000, 2); return result

@router.post("/sparse")
def sparse(body: RetrievalQuery, request: Request):
    started = perf_counter()
    with request.app.state.db.sql.connect() as db:
        result = sparse_search(db, body.query, body.top_k, _scope(request), body.model_dump(exclude_none=True))
    result["latency_ms"] = round((perf_counter()-started)*1000, 2); return result
