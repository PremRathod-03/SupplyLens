import math

import pytest

from app.providers.embedding import EmbeddingMetadata, EmbeddingResult
from app.providers.local.bge import (
    CONFIG_DIGEST,
    EMBEDDING_CONFIG,
    MODEL_REVISION,
    cls_pool,
)
from app.retrieval.bm25 import BM25Index, BM25IndexCache
from app.retrieval.context import (
    DOCUMENT_CONTEXT_VERSION,
    document_embedding_input,
    document_search_input,
)
from app.retrieval.embedding_jobs import _validate_vector
from app.retrieval.tokenization import tokenize


class MockProvider:
    metadata = EmbeddingMetadata("mock", "test", "test", 3, 8, "cpu")

    def embed_query(self, text):
        return EmbeddingResult((1.0, 0.0, 0.0), len(text.split()), self.metadata)

    def embed_documents(self, texts):
        return [
            EmbeddingResult((1.0, 0.0, 0.0), len(value.split()), self.metadata)
            for value in texts
        ]


def test_identifier_tokenization_preserves_enterprise_ids():
    assert tokenize("S014 SKU023 WH001 SH0001") == [
        "s014",
        "sku023",
        "wh001",
        "sh0001",
    ]
    assert tokenize("PO-0001, INV-0449; INR 12,450.00") == [
        "po",
        "0001",
        "inv",
        "0449",
        "inr",
        "12,450",
        "00",
    ]


def test_bm25_exact_identifier_ranks_matching_document():
    index = BM25Index(
        [("a", "supplier S014 delayed delivery"), ("b", "supplier S021 contract")]
    )
    hits = index.search("s014", top_k=2)
    assert hits and hits[0].chunk_id == "a"


def test_bm25_context_disambiguates_identical_supplier_clauses():
    clause = "Notify Arbor within 24 hours of an expected delivery delay."
    rows = [
        {"chunk_id": "s006", "text": clause, "document_logical_id": "CONTRACT-CT006", "document_type": "CONTRACT", "supplier_id": "S006", "supplier_name": "Arbor Supplier 6", "section_title": "Delivery obligations", "clause_id": "2"},
        {"chunk_id": "s014", "text": clause, "document_logical_id": "CONTRACT-CT014", "document_type": "CONTRACT", "supplier_id": "S014", "supplier_name": "Arbor Supplier 14", "section_title": "Delivery obligations", "clause_id": "2"},
    ]
    index = BM25Index(
        [(row["chunk_id"], document_search_input(row)) for row in rows]
    )
    assert index.search("S014 delay notification", 2)[0].chunk_id == "s014"


def test_embedding_context_is_versioned_and_source_text_is_preserved():
    row = {
        "text": "Notify Arbor within 24 hours of an expected delivery delay.",
        "document_logical_id": "CONTRACT-CT014",
        "document_type": "CONTRACT",
        "supplier_id": "S014",
        "supplier_name": "Arbor Kaul Woodworks 14",
        "section_title": "2 Delivery obligations and delay notification",
        "clause_id": "2",
    }
    prepared = document_embedding_input(row)
    assert DOCUMENT_CONTEXT_VERSION == "document-metadata-context-v1"
    assert prepared.startswith(
        "Document: CONTRACT-CT014; Type: CONTRACT; Supplier ID: S014"
    )
    assert prepared.split("Source passage:\n", 1)[1] == row["text"]
    assert "Supplier ID: S014" in document_search_input(row)


def test_bm25_ranking_matches_independent_formula_and_length_normalization():
    index = BM25Index([("short", "apple apple"), ("long", "apple orange orange orange")])
    hits = index.search("apple", top_k=2)
    n = 2
    df = 2
    idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
    avgdl = 3.0
    expected_short = idf * (2 * 2.5) / (2 + 1.5 * (1 - 0.75 + 0.75 * 2 / avgdl))
    assert hits[0].chunk_id == "short"
    assert hits[0].score == pytest.approx(expected_short)


def test_bm25_empty_query_and_top_k():
    index = BM25Index([("a", "delivery")])
    assert index.search("", 20) == []
    assert len(index.search("delivery", 100)) == 1
    assert BM25Index([]).search("delivery") == []


def test_cache_reuses_per_scope_and_filter_then_invalidates_fingerprint():
    cache = BM25IndexCache(max_entries=3, max_documents=10)
    builds = 0

    def builder():
        nonlocal builds
        builds += 1
        return [{"chunk_id": "a", "text": "S014 delivery", "access_scope": "LOCAL_DEMO"}]

    first, hit1 = cache.get_or_build("LOCAL_DEMO", {}, "version-1", builder)
    second, hit2 = cache.get_or_build("LOCAL_DEMO", {}, "version-1", builder)
    restricted, hit3 = cache.get_or_build("RESTRICTED", {}, "version-1", builder)
    updated, hit4 = cache.get_or_build("LOCAL_DEMO", {}, "version-2", builder)
    assert not hit1 and hit2 and not hit3 and not hit4
    assert first is second
    assert restricted is not first
    assert updated is not first
    assert builds == 3
    assert cache.get_or_build("LOCAL_DEMO", {}, "version-2", builder)[1]


def test_cls_pooling_and_embedding_identity_are_explicit():
    import torch

    hidden = torch.tensor([[[1.0, 2.0], [10.0, 20.0]]])
    assert torch.equal(cls_pool(hidden), torch.tensor([[1.0, 2.0]]))
    assert len(MODEL_REVISION) == 40
    assert len(CONFIG_DIGEST) == 64
    assert MODEL_REVISION in CONFIG_DIGEST or EMBEDDING_CONFIG.endswith(CONFIG_DIGEST[:12])


def test_vectors_require_verified_dimension_finite_values_and_l2_norm():
    _validate_vector((0.6, 0.8), 2)
    with pytest.raises(ValueError, match="invalid"):
        _validate_vector((float("nan"), 0.0), 2)
    with pytest.raises(ValueError, match="normalized"):
        _validate_vector((2.0, 0.0), 2)
    with pytest.raises(ValueError, match="invalid"):
        _validate_vector((1.0,), 2)


def test_mock_embedding_batch_metadata():
    provider = MockProvider()
    result = provider.embed_documents(["one", "two"])
    assert len(result) == 2 and all(len(value.values) == 3 for value in result)
