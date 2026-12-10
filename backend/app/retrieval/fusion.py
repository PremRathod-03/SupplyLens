"""Deterministic rank fusion for compatible child-chunk candidates."""

from collections.abc import Mapping, Sequence
from typing import Any


def _chunk_id(candidate: Mapping[str, Any]) -> str:
    """Read the stable child identity from either a flattened or API hit."""
    value = candidate.get("chunk_id")
    if value is None:
        chunk = candidate.get("chunk")
        if isinstance(chunk, Mapping):
            value = chunk.get("chunk_id")
    if value is None or not str(value):
        raise ValueError("ranked retrieval candidates must include a child chunk_id")
    return str(value)


def _score(candidate: Mapping[str, Any]) -> float | None:
    value = candidate.get("score")
    return float(value) if value is not None else None


def _ranked_candidates(
    candidates: Sequence[Mapping[str, Any]],
) -> dict[str, tuple[int, Mapping[str, Any]]]:
    """Keep the best (lowest one-based rank) occurrence per child in a branch."""
    result: dict[str, tuple[int, Mapping[str, Any]]] = {}
    for position, candidate in enumerate(candidates, start=1):
        chunk_id = _chunk_id(candidate)
        raw_rank = candidate.get("rank", position)
        if isinstance(raw_rank, bool) or not isinstance(raw_rank, int) or raw_rank < 1:
            raise ValueError("candidate rank must be a positive one-based integer")
        previous = result.get(chunk_id)
        if previous is None or raw_rank < previous[0]:
            result[chunk_id] = (raw_rank, candidate)
    return result


def reciprocal_rank_fusion(
    dense_candidates: Sequence[Mapping[str, Any]],
    bm25_candidates: Sequence[Mapping[str, Any]],
    *,
    k: int = 60,
    top_k: int = 15,
) -> list[dict[str, Any]]:
    """Fuse dense and BM25 rankings by child identity using standard RRF.

    ``score`` values are copied for observability only. They are never combined;
    the fused score is ``sum(1 / (k + one_based_rank))`` across available branches.
    Candidate metadata is retained from the dense hit when present, or BM25
    otherwise. Ties are resolved by child chunk ID for stable results.
    """
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("RRF constant k must be a positive integer")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
        raise ValueError("top_k must be a non-negative integer")
    if top_k == 0:
        return []

    dense = _ranked_candidates(dense_candidates)
    bm25 = _ranked_candidates(bm25_candidates)
    chunk_ids = dense.keys() | bm25.keys()
    fused: list[dict[str, Any]] = []

    for chunk_id in chunk_ids:
        dense_hit = dense.get(chunk_id)
        bm25_hit = bm25.get(chunk_id)
        score = 0.0
        if dense_hit is not None:
            score += 1 / (k + dense_hit[0])
        if bm25_hit is not None:
            score += 1 / (k + bm25_hit[0])

        source = dense_hit[1] if dense_hit is not None else bm25_hit[1]  # type: ignore[index]
        result = dict(source)
        result.update(
            {
                "chunk_id": chunk_id,
                "score": score,
                "dense_rank": dense_hit[0] if dense_hit is not None else None,
                "dense_score": _score(dense_hit[1]) if dense_hit is not None else None,
                "bm25_rank": bm25_hit[0] if bm25_hit is not None else None,
                "bm25_score": _score(bm25_hit[1]) if bm25_hit is not None else None,
                "rrf_score": score,
            }
        )
        fused.append(result)

    fused.sort(key=lambda candidate: (-candidate["rrf_score"], candidate["chunk_id"]))
    results = fused[:top_k]
    for rank, candidate in enumerate(results, start=1):
        candidate["rank"] = rank
        candidate["rrf_rank"] = rank
    return results
