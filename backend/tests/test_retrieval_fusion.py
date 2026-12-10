import pytest

from app.retrieval.fusion import reciprocal_rank_fusion


def _hit(chunk_id: str, rank: int, score: float) -> dict:
    return {
        "rank": rank,
        "score": score,
        "chunk": {"chunk_id": chunk_id, "text": f"evidence {chunk_id}"},
        "parent_context": {"chunk_id": f"parent-{chunk_id}"},
    }


def test_rrf_matches_independently_computed_one_based_formula():
    dense = [_hit("shared", 1, 0.91), _hit("dense-only", 2, 0.73)]
    bm25 = [_hit("shared", 3, 18.0), _hit("sparse-only", 1, 7.0)]

    result = reciprocal_rank_fusion(dense, bm25, k=60, top_k=10)
    by_id = {hit["chunk_id"]: hit for hit in result}

    assert by_id["shared"]["rrf_score"] == pytest.approx(1 / 61 + 1 / 63)
    assert by_id["dense-only"]["rrf_score"] == pytest.approx(1 / 62)
    assert by_id["sparse-only"]["rrf_score"] == pytest.approx(1 / 61)
    assert by_id["shared"]["dense_rank"] == 1
    assert by_id["shared"]["dense_score"] == 0.91
    assert by_id["shared"]["bm25_rank"] == 3
    assert by_id["shared"]["bm25_score"] == 18.0
    assert result[0]["chunk_id"] == "shared"
    assert result[0]["score"] == result[0]["rrf_score"]
    assert result[0]["rank"] == result[0]["rrf_rank"] == 1


def test_rrf_is_deterministic_and_breaks_ties_by_child_id():
    dense = [_hit("b", 1, 1000.0), _hit("a", 1, 0.001)]
    assert [x["chunk_id"] for x in reciprocal_rank_fusion(dense, [])] == ["a", "b"]
    assert [x["chunk_id"] for x in reciprocal_rank_fusion(dense, [])] == ["a", "b"]


def test_rrf_deduplicates_by_exact_child_identity_and_keeps_best_branch_rank():
    dense = [_hit("child-1", 4, 0.4), _hit("child-1", 2, 0.8)]
    bm25 = [_hit("child-1", 1, 9.0)]
    [merged] = reciprocal_rank_fusion(dense, bm25)

    assert merged["dense_rank"] == 2
    assert merged["dense_score"] == 0.8
    assert merged["bm25_rank"] == 1
    assert merged["rrf_score"] == pytest.approx(1 / 62 + 1 / 61)
    assert merged["chunk"]["text"] == "evidence child-1"


def test_rrf_handles_empty_and_single_available_branches():
    assert reciprocal_rank_fusion([], []) == []
    result = reciprocal_rank_fusion([], [_hit("sparse", 2, 2.5)])
    assert len(result) == 1
    assert result[0]["bm25_rank"] == 2
    assert result[0]["dense_rank"] is None
    assert result[0]["rrf_score"] == pytest.approx(1 / 62)


@pytest.mark.parametrize(
    "kwargs", [{"k": 0}, {"k": -1}, {"top_k": -1}]
)
def test_rrf_rejects_invalid_parameters(kwargs):
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([], [], **kwargs)


def test_rrf_requires_stable_child_identity_and_valid_one_based_rank():
    with pytest.raises(ValueError, match="child chunk_id"):
        reciprocal_rank_fusion([{"rank": 1, "score": 0.2}], [])
    with pytest.raises(ValueError, match="positive one-based"):
        reciprocal_rank_fusion([_hit("child", 0, 0.2)], [])


def test_rrf_can_return_no_more_than_requested_top_k():
    candidates = [_hit(str(index), index + 1, 1.0) for index in range(4)]
    result = reciprocal_rank_fusion(candidates, [], top_k=2)
    assert len(result) == 2
    assert [hit["rank"] for hit in result] == [1, 2]
