"""Hybrid retrieval orchestration while keeping the baseline engines independent."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from time import perf_counter
from typing import Any

from app.retrieval.fusion import reciprocal_rank_fusion

DENSE_CANDIDATE_LIMIT = 20
BM25_CANDIDATE_LIMIT = 20
RRF_CONSTANT = 60
FUSED_CANDIDATE_LIMIT = 15
RERANKED_RESULT_LIMIT = 5
RERANK_TIMEOUT_SECONDS = 30.0


def reranker_passage(hit: Mapping[str, Any]) -> str:
    """Build a contextual model input while keeping the quoted evidence explicit."""
    chunk = hit["chunk"]
    fields = (
        ("Document", chunk.get("document_title")),
        ("Document identifier", chunk.get("document_logical_id")),
        ("Document type", chunk.get("document_type")),
        ("Supplier identifier", chunk.get("supplier_id")),
        ("Supplier", chunk.get("supplier_name")),
        ("Section", chunk.get("section_title")),
        ("Clause", chunk.get("clause_id")),
    )
    context = "\n".join(f"{label}: {value}" for label, value in fields if value)
    return f"{context}\nExact source evidence:\n{chunk['text']}"


def _safe_error(exc: Exception) -> str:
    """Avoid returning DB/model internals while retaining actionable status."""
    return f"{type(exc).__name__}: retrieval component unavailable"


def hybrid_search(
    *,
    query: str,
    dense_call: Callable[[], dict[str, Any]],
    bm25_call: Callable[[], dict[str, Any]],
    reranker: Any | None = None,
    reranker_factory: Callable[[], Any] | None = None,
    use_reranker: bool = False,
    reranker_timeout_seconds: float = RERANK_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run independent top-20 branches, fuse by RRF, and optionally rerank top 15.

    Branch callbacks are invoked separately so a failed/aborted DB transaction in
    one retrieval path cannot poison the other. A failed branch degrades results
    to the surviving ranking and is always surfaced in the response.
    """
    started = perf_counter()
    components: dict[str, float | None] = {"dense_ms": None, "bm25_ms": None, "rrf_ms": None, "reranker_ms": None}
    branch_state: dict[str, dict[str, Any]] = {}
    branch_hits: dict[str, Sequence[Mapping[str, Any]]] = {"dense": (), "bm25": ()}

    for name, call in (("dense", dense_call), ("bm25", bm25_call)):
        branch_started = perf_counter()
        try:
            result = call()
            branch_hits[name] = result.get("scores", ())
            index = result.get("index", {})
            index_documents = int(index.get("documents", 0) or 0)
            unavailable = not branch_hits[name] and index.get("ready") is False and index_documents > 0
            branch_state[name] = {
                "status": "UNAVAILABLE" if unavailable else "READY" if branch_hits[name] else "EMPTY",
                "candidate_count": len(branch_hits[name]),
                "index": index,
            }
            if unavailable:
                branch_state[name]["error"] = "Eligible documents exist, but no active retrieval index is available"
        except Exception as exc:  # one unavailable branch must not suppress its peer
            branch_state[name] = {"status": "UNAVAILABLE", "error": _safe_error(exc), "candidate_count": 0}
        components[f"{name}_ms"] = round((perf_counter() - branch_started) * 1000, 3)

    fusion_started = perf_counter()
    fused = reciprocal_rank_fusion(
        branch_hits["dense"],
        branch_hits["bm25"],
        k=RRF_CONSTANT,
        top_k=FUSED_CANDIDATE_LIMIT,
    )
    components["rrf_ms"] = round((perf_counter() - fusion_started) * 1000, 3)

    failures = [
        f"{name}: {state['error']}"
        for name, state in branch_state.items()
        if state["status"] == "UNAVAILABLE"
    ]
    mode = "RRF"
    rerank_state: dict[str, Any] | None = None

    if use_reranker:
        mode = "RRF_CROSS_ENCODER"
        if not fused:
            rerank_state = {"status": "SKIPPED_EMPTY"}
            returned = fused
        elif reranker is None and reranker_factory is None:
            failure = "Cross-encoder was not initialized"
            failures.append(failure)
            rerank_state = {"status": "UNAVAILABLE", "error": failure}
            returned = fused[:RERANKED_RESULT_LIMIT]
        else:
            rerank_started = perf_counter()
            try:
                if reranker is None:
                    assert reranker_factory is not None
                    reranker = reranker_factory()
                passages = [reranker_passage(hit) for hit in fused]
                scores = reranker.score_pairs(
                    query,
                    passages,
                    timeout_seconds=reranker_timeout_seconds,
                )
                if len(scores) != len(fused):
                    raise RuntimeError("reranker returned an incomplete score batch")
                reranked = []
                for candidate, raw_score in zip(fused, scores, strict=True):
                    item = dict(candidate)
                    item["reranker_score"] = float(raw_score)
                    reranked.append(item)
                reranked.sort(
                    key=lambda candidate: (
                        -candidate["reranker_score"],
                        candidate["rrf_rank"],
                        candidate["chunk_id"],
                    )
                )
                returned = reranked[:RERANKED_RESULT_LIMIT]
                for rank, candidate in enumerate(returned, start=1):
                    candidate["rank"] = rank
                rerank_state = {
                    "status": "READY",
                    "model": reranker.metadata.model_name,
                    "model_revision": reranker.metadata.model_revision,
                    "device": reranker.metadata.device,
                    "batch_size": reranker.metadata.batch_size,
                    "score_type": "raw_relevance_logit",
                    "candidate_count": len(fused),
                    "returned_count": len(returned),
                }
            except Exception as exc:
                failure = _safe_error(exc)
                failures.append(f"cross_encoder: {failure}")
                rerank_state = {"status": "UNAVAILABLE", "error": failure, "fallback": "RRF top five"}
                returned = fused[:RERANKED_RESULT_LIMIT]
            finally:
                components["reranker_ms"] = round((perf_counter() - rerank_started) * 1000, 3)
    else:
        returned = fused

    latency = round((perf_counter() - started) * 1000, 3)
    return {
        "method": mode,
        "scores": returned,
        "latency_ms": latency,
        "components": components,
        "degraded": bool(failures),
        "failures": failures,
        "branches": branch_state,
        "reranker": rerank_state,
        "retrieval_config": {
            "dense_candidates": DENSE_CANDIDATE_LIMIT,
            "bm25_candidates": BM25_CANDIDATE_LIMIT,
            "rrf_k": RRF_CONSTANT,
            "fused_candidates": FUSED_CANDIDATE_LIMIT,
            "reranked_candidates": FUSED_CANDIDATE_LIMIT if use_reranker else 0,
            "returned_candidates": RERANKED_RESULT_LIMIT if use_reranker else FUSED_CANDIDATE_LIMIT,
            "reranker_timeout_seconds": reranker_timeout_seconds if use_reranker else None,
            "duplicate_policy": "deduplicate by child chunk id; preserve distinct spans",
        },
    }
