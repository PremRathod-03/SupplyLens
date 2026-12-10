from types import SimpleNamespace

from app.retrieval.evaluate import (
    IDENTIFIER_CATEGORIES,
    _aggregate_method,
    _metrics,
    _span_metrics,
    _span_ranks,
)
from app.retrieval.hybrid import hybrid_search, reranker_passage


def _hit(chunk_id: str, rank: int, score: float, *, doc: str = "CONTRACT-1") -> dict:
    return {
        "rank": rank,
        "score": score,
        "chunk": {
            "chunk_id": chunk_id,
            "text": f"Exact clause evidence for {chunk_id}.",
            "document_title": "Supplier Contract",
            "document_logical_id": doc,
            "document_type": "CONTRACT",
            "document_version": 1,
            "document_id": "doc-1",
            "supplier_id": "S014",
            "supplier_name": "Arbor Supply",
            "section_title": "Delivery obligations",
            "clause_id": "2",
            "page_start": 1,
            "page_end": 1,
        },
        "parent_context": {"text": "Parent text is kept separately."},
        "related_entities": [{"entity_type": "supplier", "entity_id": "S014"}],
    }


class MockReranker:
    metadata = SimpleNamespace(
        model_name="mock-reranker",
        model_revision="immutable-test-revision",
        device="cpu",
        batch_size=2,
    )

    def __init__(self, scores: list[float]) -> None:
        self.scores = scores
        self.calls = []

    def score_pairs(self, query, passages, timeout_seconds=None):
        self.calls.append((query, passages, timeout_seconds))
        return self.scores[: len(passages)]


def test_contextual_reranker_input_keeps_source_quote_separate():
    hit = _hit("child-a", 1, 10.0)
    passage = reranker_passage(hit)
    assert "Document identifier: CONTRACT-1" in passage
    assert "Supplier identifier: S014" in passage
    assert "Section: Delivery obligations" in passage
    assert "Clause: 2" in passage
    assert "Exact source evidence:\nExact clause evidence for child-a." in passage


def test_hybrid_runs_branches_independently_and_reports_partial_failure():
    def bm25():
        return {"scores": [_hit("sparse", 1, 7.2)], "index": {"ready": True}}

    def failed_dense():
        raise RuntimeError("database secret should not escape")

    result = hybrid_search(
        query="query", dense_call=failed_dense, bm25_call=bm25
    )
    assert result["method"] == "RRF"
    assert result["degraded"] is True
    assert result["branches"]["dense"]["status"] == "UNAVAILABLE"
    assert "database secret" not in result["failures"][0]
    assert result["scores"][0]["chunk"]["chunk_id"] == "sparse"
    assert result["scores"][0]["bm25_rank"] == 1
    assert result["scores"][0]["dense_rank"] is None


def test_dense_missing_active_vectors_is_degraded_when_documents_are_eligible():
    result = hybrid_search(
        query="query",
        dense_call=lambda: {
            "scores": [],
            "index": {"ready": False, "documents": 3},
        },
        bm25_call=lambda: {
            "scores": [_hit("sparse", 1, 7.2)],
            "index": {"ready": True, "documents": 3},
        },
    )
    assert result["degraded"] is True
    assert result["branches"]["dense"]["status"] == "UNAVAILABLE"
    assert result["branches"]["bm25"]["status"] == "READY"
    assert result["scores"][0]["chunk"]["chunk_id"] == "sparse"
    assert "no active retrieval index" in result["failures"][0]


def test_empty_dense_scope_is_not_misreported_as_unavailable():
    result = hybrid_search(
        query="query",
        dense_call=lambda: {"scores": [], "index": {"ready": False, "documents": 0}},
        bm25_call=lambda: {"scores": [], "index": {"ready": True, "documents": 0}},
    )
    assert result["degraded"] is False
    assert result["branches"]["dense"]["status"] == "EMPTY"


def test_reranker_scores_and_provenance_survive_stable_top_five_order():
    dense_hits = [_hit(f"chunk-{index}", index + 1, 0.9 - index * 0.01) for index in range(8)]
    sparse_hits = [_hit(f"chunk-{index}", index + 1, 20.0 - index) for index in range(8)]
    reranker = MockReranker([float(index) for index in range(15)])
    result = hybrid_search(
        query="Which clause applies?",
        dense_call=lambda: {"scores": dense_hits, "index": {"ready": True}},
        bm25_call=lambda: {"scores": sparse_hits, "index": {"ready": True}},
        reranker=reranker,
        use_reranker=True,
    )

    assert result["method"] == "RRF_CROSS_ENCODER"
    assert result["reranker"]["status"] == "READY"
    assert result["reranker"]["score_type"] == "raw_relevance_logit"
    assert len(result["scores"]) == 5
    assert result["scores"][0]["reranker_score"] == 7.0
    assert result["scores"][0]["rank"] == 1
    assert result["scores"][0]["rrf_rank"] is not None
    assert result["scores"][0]["dense_rank"] is not None
    assert result["scores"][0]["bm25_rank"] is not None
    assert result["scores"][0]["parent_context"]
    assert reranker.calls[0][2] == 30.0
    assert "Exact source evidence:" in reranker.calls[0][1][0]


def test_timeout_returns_disclosed_rrf_fallback():
    class TimedOutReranker(MockReranker):
        def score_pairs(self, query, passages, timeout_seconds=None):
            raise TimeoutError("deadline exceeded")

    result = hybrid_search(
        query="q",
        dense_call=lambda: {"scores": [_hit("dense", 1, 0.8)], "index": {}},
        bm25_call=lambda: {"scores": [_hit("bm25", 1, 4.0)], "index": {}},
        reranker=TimedOutReranker([]),
        use_reranker=True,
    )
    assert result["degraded"] is True
    assert result["reranker"]["status"] == "UNAVAILABLE"
    assert result["reranker"]["fallback"] == "RRF top five"
    assert all(hit.get("reranker_score") is None for hit in result["scores"])


def test_empty_branches_return_empty_candidates_without_loading_reranker():
    reranker = MockReranker([])
    result = hybrid_search(
        query="q",
        dense_call=lambda: {"scores": [], "index": {}},
        bm25_call=lambda: {"scores": [], "index": {}},
        reranker=reranker,
        use_reranker=True,
    )
    assert result["scores"] == []
    assert result["reranker"]["status"] == "SKIPPED_EMPTY"
    assert reranker.calls == []


def test_document_metrics_match_independent_example_and_respect_output_depth():
    rows = [{
        "expected_document_ids": ["A", "B"],
        "retrieved_document_ids": ["A", "C", "B"],
    }]
    metrics = _metrics(rows, max_depth=15)
    assert metrics["precision@5"] == 0.4
    assert metrics["recall@5"] == 1.0
    assert metrics["mrr"] == 1.0
    assert metrics["recall@20"] is None
    five_result_ndcg = _metrics(rows, max_depth=5)
    assert "ndcg@5" in five_result_ndcg
    assert "ndcg@10" not in five_result_ndcg


def test_evidence_mrr_uses_first_retrieved_span_not_label_order():
    row = {
        "ground_truth": [{"evidence_exact": "later"}, {"evidence_exact": "earlier"}],
        "evidence_span_ranks": {"label-listed-first": 2, "label-listed-second": 1},
    }
    assert _span_metrics([row], max_depth=15)["evidence_mrr"] == 1.0


def test_e4_separation_uses_raw_logits_and_includes_po_identifier_category():
    assert "purchase_order_identifier" in IDENTIFIER_CATEGORIES
    answerable = {
        "expected_document_ids": ["A"],
        "retrieved_document_ids": ["A"],
        "category": "contract_clause",
        "ground_truth": [],
        "evidence_span_ranks": {},
        "top_score": 5.0,
        "top_rrf_score": 0.03,
        "top_reranker_score": 5.0,
        "hits": [{}],
    }
    irrelevant = {
        "expected_document_ids": [],
        "retrieved_document_ids": ["B"],
        "category": "irrelevant",
        "ground_truth": [],
        "evidence_span_ranks": {},
        "top_score": -3.0,
        "top_rrf_score": 0.03,
        "top_reranker_score": -3.0,
        "hits": [{}],
    }
    metrics = _aggregate_method(
        "E4_RRF_RERANKED",
        [answerable, irrelevant],
        [1.0, 1.0],
        {},
        max_depth=5,
    )["unanswerable"]
    assert metrics["top_score_gap_answerable_minus_unanswerable"] == 8.0
    assert metrics["top_rrf_score_gap_answerable_minus_unanswerable"] == 0.0
    assert metrics["top_reranker_raw_logit_gap_answerable_minus_unanswerable"] == 8.0


def test_source_span_metric_accepts_exact_quote_in_enclosing_section_chunk():
    expected = {
        "document_id": "CONTRACT-CT014",
        "version": 1,
        "page": 1,
        "clause": "S2",
        "evidence_exact": "Notify Arbor within 24 hours",
    }
    exact = _hit("exact", 1, 0.5)
    exact["chunk"].update({
        "document_logical_id": "CONTRACT-CT014",
        "document_version": 1,
        "page_start": 1,
        "page_end": 1,
        # The labelled source text is a subclause inside this extracted
        # section-level chunk, so clause identifiers legitimately differ.
        "clause_id": "6",
        "text": "Notify Arbor within 24 hours of an expected delivery delay.",
    })
    wrong_version = _hit("wrong-version", 2, 0.4)
    wrong_version["chunk"].update(exact["chunk"])
    wrong_version["chunk"]["document_version"] = 2

    ranks = _span_ranks([exact, wrong_version], [expected])
    assert list(ranks.values()) == [1]
