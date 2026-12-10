from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Lock
from time import sleep
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.retrieval import api
from app.retrieval.api import router


class _Connection:
    @contextmanager
    def connect(self):
        yield object()


class _MockEmbeddingProvider:
    def __init__(self, **_kwargs):
        pass


class _MockReranker:
    def __init__(self, **_kwargs):
        self.metadata = SimpleNamespace(
            model_name="mock", model_revision="test", device="cpu", batch_size=2
        )

    def score_pairs(self, _query, passages, timeout_seconds=None):
        return [float(len(passages) - index) for index in range(len(passages))]


def _hit(chunk_id: str, rank: int, score: float) -> dict:
    return {
        "rank": rank,
        "score": score,
        "chunk": {
            "chunk_id": chunk_id,
            "text": f"evidence {chunk_id}",
            "document_title": "Contract",
            "document_logical_id": "CONTRACT-CT014",
            "document_type": "CONTRACT",
            "document_version": 1,
            "document_id": "doc-id",
            "supplier_id": "S014",
            "supplier_name": "Supplier 14",
            "section_title": "Delivery",
            "clause_id": "2",
            "page_start": 1,
            "page_end": 1,
        },
        "parent_context": None,
        "related_entities": [],
    }


def _client() -> TestClient:
    app = FastAPI()
    app.state.db = SimpleNamespace(sql=_Connection())
    app.include_router(router)
    return TestClient(app)


def test_rrf_api_returns_fused_ranks_and_component_status(monkeypatch):
    monkeypatch.setattr(api, "BGEEmbeddingProvider", _MockEmbeddingProvider)
    monkeypatch.setattr(
        api,
        "dense_search",
        lambda *_args, **_kwargs: {"scores": [_hit("shared", 1, 0.8)], "index": {"ready": True}},
    )
    monkeypatch.setattr(
        api,
        "sparse_search",
        lambda *_args, **_kwargs: {"scores": [_hit("shared", 1, 9.0)], "index": {"ready": True}},
    )
    monkeypatch.setattr(api, "_provider", None)

    response = _client().post("/api/v1/retrieval/rrf", json={"query": "delivery notice"})

    assert response.status_code == 200
    body = response.json()
    assert body["method"] == "RRF"
    assert body["scores"][0]["rrf_score"] == 2 / 61
    assert body["scores"][0]["dense_rank"] == body["scores"][0]["bm25_rank"] == 1
    assert body["branches"]["dense"]["status"] == "READY"
    assert body["components"]["rrf_ms"] is not None


def test_reranked_api_returns_raw_score_and_original_ranks(monkeypatch):
    monkeypatch.setattr(api, "BGEEmbeddingProvider", _MockEmbeddingProvider)
    monkeypatch.setattr(api, "BGEReranker", _MockReranker)
    monkeypatch.setattr(
        api,
        "dense_search",
        lambda *_args, **_kwargs: {"scores": [_hit("shared", 1, 0.8)], "index": {"ready": True}},
    )
    monkeypatch.setattr(
        api,
        "sparse_search",
        lambda *_args, **_kwargs: {"scores": [_hit("shared", 1, 9.0)], "index": {"ready": True}},
    )
    monkeypatch.setattr(api, "_provider", None)
    monkeypatch.setattr(api, "_reranker", None)

    response = _client().post("/api/v1/retrieval/reranked", json={"query": "delivery notice"})

    assert response.status_code == 200
    body = response.json()
    assert body["method"] == "RRF_CROSS_ENCODER"
    assert body["scores"][0]["reranker_score"] == 1.0
    assert body["scores"][0]["dense_rank"] == 1
    assert body["scores"][0]["bm25_rank"] == 1
    assert body["reranker"]["score_type"] == "raw_relevance_logit"


def test_empty_reranked_search_does_not_load_model(monkeypatch):
    loads = []

    def make_reranker(**_kwargs):
        loads.append(True)
        return _MockReranker()

    monkeypatch.setattr(api, "BGEEmbeddingProvider", _MockEmbeddingProvider)
    monkeypatch.setattr(api, "BGEReranker", make_reranker)
    monkeypatch.setattr(api, "dense_search", lambda *_args, **_kwargs: {
        "scores": [], "index": {"ready": False, "documents": 0},
    })
    monkeypatch.setattr(api, "sparse_search", lambda *_args, **_kwargs: {
        "scores": [], "index": {"ready": True, "documents": 0},
    })
    monkeypatch.setattr(api, "_provider", None)
    monkeypatch.setattr(api, "_reranker", None)

    response = _client().post("/api/v1/retrieval/reranked", json={"query": "no candidates"})

    assert response.status_code == 200
    assert response.json()["reranker"]["status"] == "SKIPPED_EMPTY"
    assert loads == []


def test_reranker_model_initializes_once_under_concurrent_first_requests(monkeypatch):
    loads = []
    guard = Lock()

    def make_reranker(**_kwargs):
        sleep(0.02)
        with guard:
            loads.append(True)
        return object()

    monkeypatch.setattr(api, "BGEReranker", make_reranker)
    monkeypatch.setattr(api, "_reranker", None)
    with ThreadPoolExecutor(max_workers=6) as pool:
        instances = list(pool.map(lambda _: api._get_reranker(), range(6)))

    assert len(loads) == 1
    assert all(instance is instances[0] for instance in instances)
