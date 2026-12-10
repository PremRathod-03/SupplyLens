"""Controlled E1-E4 retrieval evaluation with document and source-span metrics."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from typing import Any

from app.config import Settings
from app.db.connections import Connections
from app.providers.local.bge import BGEEmbeddingProvider
from app.providers.local.bge_reranker import BGEReranker
from app.retrieval.hybrid import hybrid_search
from app.retrieval.service import dense_search, sparse_search

ROOT = Path(__file__).resolve().parents[3]
DATASET = ROOT / "evals" / "retrieval-phase4d.json"
DEVELOPMENT_DATASET = ROOT / "evals" / "retrieval-baseline.json"
METHODS = ("E1_DENSE", "E2_BM25", "E3_RRF", "E4_RRF_RERANKED")
IDENTIFIER_CATEGORIES = {
    "exact_supplier_identifier",
    "exact_identifier",
    "exact_identifier_absent_from_documents",
    "product_sku",
    "purchase_order_identifier",
    "purchase_order_reference",
    "invoice_identifier",
}


def _unique_documents(results: list[dict[str, Any]]) -> list[str]:
    ordered: list[str] = []
    for result in results:
        logical_id = str(result["chunk"].get("document_logical_id") or result["chunk"]["document_id"])
        if logical_id not in ordered:
            ordered.append(logical_id)
    return ordered


def _ndcg(retrieved: list[str], expected: set[str], cutoff: int = 10) -> float:
    dcg = sum(
        1 / math.log2(rank + 1)
        for rank, doc_id in enumerate(retrieved[:cutoff], start=1)
        if doc_id in expected
    )
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(len(expected), cutoff) + 1))
    return dcg / ideal if ideal else 0.0


def _metrics(rows: list[dict[str, Any]], *, max_depth: int = 20) -> dict[str, float | int | None]:
    answerable = [row for row in rows if row["expected_document_ids"]]
    if not answerable:
        return {"answerable_questions": 0}
    metrics: dict[str, float | int | None] = {"answerable_questions": len(answerable)}
    for cutoff in (5, 10, 20):
        if max_depth < cutoff:
            metrics[f"precision@{cutoff}"] = None
            metrics[f"recall@{cutoff}"] = None
            continue
        metrics[f"precision@{cutoff}"] = mean(
            len(set(row["retrieved_document_ids"][:cutoff]) & set(row["expected_document_ids"]))
            / cutoff
            for row in answerable
        )
        metrics[f"recall@{cutoff}"] = mean(
            len(set(row["retrieved_document_ids"][:cutoff]) & set(row["expected_document_ids"]))
            / len(row["expected_document_ids"])
            for row in answerable
        )
    metrics["hit_rate@5"] = mean(
        bool(set(row["retrieved_document_ids"][:5]) & set(row["expected_document_ids"]))
        for row in answerable
    )
    metrics["mrr"] = mean(
        next(
            (
                1 / rank
                for rank, doc_id in enumerate(row["retrieved_document_ids"], start=1)
                if doc_id in set(row["expected_document_ids"])
            ),
            0.0,
        )
        for row in answerable
    )
    for cutoff in (5, 10, 20):
        if max_depth < cutoff:
            continue
        metrics[f"ndcg@{cutoff}"] = mean(
            _ndcg(row["retrieved_document_ids"], set(row["expected_document_ids"]), cutoff)
            for row in answerable
        )
    return metrics


def _percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(quantile * len(ordered)) - 1)
    return ordered[index]


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _span_key(span: dict[str, Any]) -> tuple[str, str, int | None, str | None, str]:
    page = span.get("page")
    return (
        str(span.get("document_id", "")),
        str(span.get("version", "")),
        int(page) if page is not None else None,
        str(span["clause"]) if span.get("clause") is not None else None,
        _normalize_text(str(span.get("evidence_exact", ""))),
    )


def _matches_span(hit: dict[str, Any], span: dict[str, Any]) -> bool:
    chunk = hit["chunk"]
    if str(chunk.get("document_logical_id", "")) != str(span.get("document_id", "")):
        return False
    if str(chunk.get("document_version", "")) != str(span.get("version", "")):
        return False
    page = span.get("page")
    if page is not None and not (
        int(chunk.get("page_start", 0)) <= int(page) <= int(chunk.get("page_end", 0))
    ):
        return False
    evidence = _normalize_text(str(span.get("evidence_exact", "")))
    # Some source PDFs contain S1/S2 subclauses inside one extracted section
    # chunk. The chunk's clause_id is then the enclosing section (for example,
    # "6"), while the exact quoted source phrase still proves the target span.
    # Page, version, document identity and exact text remain mandatory.
    return bool(evidence) and evidence in _normalize_text(str(chunk.get("text", "")))


def _span_ranks(hits: list[dict[str, Any]], spans: list[dict[str, Any]]) -> dict[str, int | None]:
    ranks: dict[tuple[str, str, int | None, str | None, str], int | None] = {
        _span_key(span): None for span in spans
    }
    span_by_key = {_span_key(span): span for span in spans}
    for rank, hit in enumerate(hits, start=1):
        for key, span in span_by_key.items():
            if ranks[key] is None and _matches_span(hit, span):
                ranks[key] = rank
    return {"|".join(map(str, key)): rank for key, rank in ranks.items()}


def _span_metrics(rows: list[dict[str, Any]], *, max_depth: int) -> dict[str, float | int | None]:
    answerable = [row for row in rows if row["ground_truth"]]
    if not answerable:
        return {"questions_with_evidence_spans": 0}
    result: dict[str, float | int | None] = {"questions_with_evidence_spans": len(answerable)}
    for cutoff in (5, 10, 20):
        if max_depth < cutoff:
            result[f"evidence_precision@{cutoff}"] = None
            result[f"evidence_recall@{cutoff}"] = None
            continue
        total_retrieved = 0
        recalls = []
        for row in answerable:
            keys = set(row["evidence_span_ranks"])
            retrieved = {key for key, rank in row["evidence_span_ranks"].items() if rank is not None and rank <= cutoff}
            total_retrieved += len(retrieved)
            recalls.append(len(retrieved) / len(keys) if keys else 0.0)
        result[f"evidence_precision@{cutoff}"] = total_retrieved / (len(answerable) * cutoff)
        result[f"evidence_recall@{cutoff}"] = mean(recalls)
    result["evidence_hit_rate@5"] = mean(
        any(rank is not None and rank <= 5 for rank in row["evidence_span_ranks"].values())
        for row in answerable
    )
    result["evidence_mrr"] = mean(
        1 / min(ranks) if (ranks := [rank for rank in row["evidence_span_ranks"].values() if rank is not None]) else 0.0
        for row in answerable
    )
    return result


def _canonical_questions_hash(questions: list[dict[str, Any]]) -> str:
    canonical = json.dumps(questions, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_dataset(dataset: dict[str, Any], *, require_frozen: bool = False) -> str:
    questions = dataset["questions"]
    ids = [str(question["question_id"]) for question in questions]
    if len(ids) != len(set(ids)):
        raise ValueError("evaluation question_id values must be unique")
    normalized_by_split: dict[str, set[str]] = {}
    templates_by_split: dict[str, set[str]] = {}
    for question in questions:
        split = str(question["split"])
        query = _normalize_text(str(question["query"]))
        normalized_by_split.setdefault(split, set()).add(query)
        if question.get("question_template"):
            templates_by_split.setdefault(split, set()).add(str(question["question_template"]).strip().casefold())
    overlap = normalized_by_split.get("development", set()) & normalized_by_split.get("held_out", set())
    if overlap:
        raise ValueError("development and held-out queries contain an exact wording duplicate")
    template_overlap = templates_by_split.get("development", set()) & templates_by_split.get("held_out", set())
    if template_overlap:
        raise ValueError("development and held-out splits share a question template")
    digest = _canonical_questions_hash(questions)
    expected_digest = dataset.get("frozen_questions_sha256")
    if require_frozen and (dataset.get("held_out_frozen") is not True or not expected_digest):
        raise ValueError("held-out evaluation is blocked until questions and labels are frozen")
    if expected_digest and digest != expected_digest:
        raise ValueError("frozen evaluation questions/labels checksum does not match")
    return digest


def _ranked_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for rank, hit in enumerate(hits, start=1):
        chunk = hit["chunk"]
        output.append({
            "rank": rank,
            "chunk_id": chunk["chunk_id"],
            "document_id": chunk.get("document_logical_id"),
            "document_version": chunk.get("document_version"),
            "page_start": chunk.get("page_start"),
            "page_end": chunk.get("page_end"),
            "clause_id": chunk.get("clause_id"),
            "score": hit.get("score"),
            "dense_rank": hit.get("dense_rank"),
            "dense_score": hit.get("dense_score"),
            "bm25_rank": hit.get("bm25_rank"),
            "bm25_score": hit.get("bm25_score"),
            "rrf_rank": hit.get("rrf_rank"),
            "rrf_score": hit.get("rrf_score"),
            "reranker_score": hit.get("reranker_score"),
            "evidence": chunk.get("text", ""),
            "parent_context": hit.get("parent_context"),
            "related_entities": hit.get("related_entities", []),
        })
    return output


def _query_method(
    method: str,
    *,
    db_engine: Any,
    provider: BGEEmbeddingProvider,
    reranker: BGEReranker | None,
    question: dict[str, Any],
) -> dict[str, Any]:
    filters = question.get("filters")
    query = question["query"]
    scope = question["access_scope"]

    if method == "E1_DENSE":
        with db_engine.connect() as db:
            return dense_search(db, provider, query, 20, scope, filters)
    if method == "E2_BM25":
        with db_engine.connect() as db:
            return sparse_search(db, query, 20, scope, filters)

    def run_dense():
        with db_engine.connect() as db:
            return dense_search(db, provider, query, 20, scope, filters)

    def run_bm25():
        with db_engine.connect() as db:
            return sparse_search(db, query, 20, scope, filters)

    return hybrid_search(
        query=query,
        dense_call=run_dense,
        bm25_call=run_bm25,
        reranker=reranker,
        use_reranker=(method == "E4_RRF_RERANKED"),
    )


def _aggregate_method(
    method: str,
    details: list[dict[str, Any]],
    latencies: list[float],
    component_latencies: dict[str, list[float]],
    *,
    max_depth: int,
) -> dict[str, Any]:
    answerable = [row for row in details if row["expected_document_ids"]]
    unanswerable = [row for row in details if not row["expected_document_ids"]]
    categories = sorted({row["category"] for row in answerable})
    category_metrics = {
        category: {
            "documents": _metrics([row for row in answerable if row["category"] == category], max_depth=max_depth),
            "evidence_spans": _span_metrics([row for row in answerable if row["category"] == category], max_depth=max_depth),
        }
        for category in categories
    }
    identifier_rows = [row for row in answerable if row["category"] in IDENTIFIER_CATEGORIES]
    answerable_scores = [row["top_score"] for row in answerable if row["top_score"] is not None]
    unanswerable_scores = [row["top_score"] for row in unanswerable if row["top_score"] is not None]
    answerable_rrf_scores = [row["top_rrf_score"] for row in answerable if row["top_rrf_score"] is not None]
    unanswerable_rrf_scores = [row["top_rrf_score"] for row in unanswerable if row["top_rrf_score"] is not None]
    answerable_reranker_scores = [row["top_reranker_score"] for row in answerable if row["top_reranker_score"] is not None]
    unanswerable_reranker_scores = [row["top_reranker_score"] for row in unanswerable if row["top_reranker_score"] is not None]
    components = {
        name: {
            "samples": len(values),
            "p50_ms": round(median(values), 3) if values else None,
            "p95_ms": round(_percentile(values, 0.95) or 0.0, 3) if values else None,
        }
        for name, values in component_latencies.items()
    }
    return {
        "document_metrics": _metrics(answerable, max_depth=max_depth),
        "evidence_span_metrics": _span_metrics(answerable, max_depth=max_depth),
        "exact_identifier_document_metrics": _metrics(identifier_rows, max_depth=max_depth),
        "category_metrics": category_metrics,
        "unanswerable": {
            "questions": len(unanswerable),
            "any_result_count": sum(bool(row["hits"]) for row in unanswerable),
            "mean_results_at_5": mean(min(len(row["hits"]), 5) for row in unanswerable) if unanswerable else None,
            "mean_top_score": mean(unanswerable_scores) if unanswerable_scores else None,
            "answerable_mean_top_score": mean(answerable_scores) if answerable_scores else None,
            "top_score_gap_answerable_minus_unanswerable": mean(answerable_scores) - mean(unanswerable_scores)
            if answerable_scores and unanswerable_scores else None,
            "top_score_kind": {
                "E1_DENSE": "cosine_similarity",
                "E2_BM25": "bm25_relevance",
                "E3_RRF": "rrf_score",
                "E4_RRF_RERANKED": "raw_relevance_logit; successfully reranked queries only",
            }[method],
            "top_rrf_score_gap_answerable_minus_unanswerable": mean(answerable_rrf_scores) - mean(unanswerable_rrf_scores)
            if answerable_rrf_scores and unanswerable_rrf_scores else None,
            "top_reranker_raw_logit_gap_answerable_minus_unanswerable": mean(answerable_reranker_scores) - mean(unanswerable_reranker_scores)
            if answerable_reranker_scores and unanswerable_reranker_scores else None,
            "reranker_answerable_score_samples": len(answerable_reranker_scores),
            "reranker_unanswerable_score_samples": len(unanswerable_reranker_scores),
            "interpretation": "descriptive raw score separation only; no calibrated abstention threshold",
        },
        "latency_ms": {
            "warm_request_samples": len(latencies),
            "p50": round(median(latencies), 3) if latencies else None,
            "p95": round(_percentile(latencies, 0.95) or 0.0, 3) if latencies else None,
            "component_latency": components,
        },
        "questions": details,
    }


def evaluate(
    split: str,
    *,
    dataset_path: Path = DATASET,
    selected_methods: tuple[str, ...] = METHODS,
) -> dict[str, Any]:
    raw_dataset = dataset_path.read_bytes()
    dataset = json.loads(raw_dataset)
    digest = validate_dataset(dataset, require_frozen=(split == "held_out"))
    questions = [
        question
        for question in dataset["questions"]
        if split == "all" or question["split"] == split
    ]
    if not questions:
        raise ValueError(f"no evaluation questions found for split {split}")
    unknown_methods = set(selected_methods) - set(METHODS)
    if unknown_methods:
        raise ValueError(f"unknown methods: {', '.join(sorted(unknown_methods))}")

    connections = Connections(Settings())
    provider = BGEEmbeddingProvider(device="cpu")
    cold_started = perf_counter()
    provider.embed_query("Cold initialization measurement")
    embedding_cold_ms = (perf_counter() - cold_started) * 1000

    reranker: BGEReranker | None = None
    reranker_cold_ms: float | None = None
    if "E4_RRF_RERANKED" in selected_methods:
        reranker = BGEReranker(device="cpu", batch_size=2)
        first_use_started = perf_counter()
        reranker.score_pairs("Local reranker readiness measurement", ["A small representative evidence passage."], timeout_seconds=180.0)
        reranker_cold_ms = (perf_counter() - first_use_started) * 1000

    # Build the BM25 cache before timed question runs. Its one-time cost is
    # reported separately; the Phase 4C implementation already fingerprints
    # corpus identity for each search and reuses the cached scorer thereafter.
    sparse_started = perf_counter()
    with connections.sql.connect() as db:
        sparse_search(db, "delivery notification warmup", 20, "LOCAL_DEMO")
    sparse_cold_build_ms = (perf_counter() - sparse_started) * 1000

    details: dict[str, list[dict[str, Any]]] = {method: [] for method in selected_methods}
    latencies: dict[str, list[float]] = {method: [] for method in selected_methods}
    component_latencies: dict[str, dict[str, list[float]]] = {method: {} for method in selected_methods}
    signature_questions = [question for question in questions if question.get("signature_scenario")]

    for question in questions:
        expected = list(question["expected_document_ids"])
        for method in selected_methods:
            started = perf_counter()
            result = _query_method(
                method,
                db_engine=connections.sql,
                provider=provider,
                reranker=reranker,
                question=question,
            )
            latency = (perf_counter() - started) * 1000
            latencies[method].append(latency)
            for name, value in result.get("components", {}).items():
                if value is not None:
                    component_latencies[method].setdefault(name, []).append(float(value))
            hits = result.get("scores", [])
            retrieved = _unique_documents(hits)
            ground_truth = question.get("ground_truth", [])
            span_ranks = _span_ranks(hits, ground_truth)
            ranked_hits = _ranked_hits(hits)
            row = {
                "question_id": question["question_id"],
                "split": question["split"],
                "category": question["category"],
                "query": question["query"],
                "signature_scenario": bool(question.get("signature_scenario")),
                "expected_document_ids": expected,
                "ground_truth": ground_truth,
                "retrieved_document_ids": retrieved,
                "evidence_span_ranks": span_ranks,
                "top_score": float(hits[0]["reranker_score"])
                if hits and method == "E4_RRF_RERANKED" and hits[0].get("reranker_score") is not None
                else float(hits[0]["score"])
                if hits and method != "E4_RRF_RERANKED" else None,
                "top_rrf_score": float(hits[0].get("rrf_score", hits[0]["score"])) if hits else None,
                "top_reranker_score": float(hits[0]["reranker_score"])
                if hits and hits[0].get("reranker_score") is not None else None,
                "latency_ms": round(latency, 3),
                "method_response": {key: value for key, value in result.items() if key not in {"scores"}},
                "hits": ranked_hits,
            }
            details[method].append(row)

    connections.close()
    outputs = {
        method: _aggregate_method(
            method,
            rows,
            latencies[method],
            component_latencies[method],
            max_depth={"E1_DENSE": 20, "E2_BM25": 20, "E3_RRF": 15, "E4_RRF_RERANKED": 5}[method],
        )
        for method, rows in details.items()
    }
    signature = {
        method: [row for row in details[method] if row["signature_scenario"]]
        for method in details
    }
    return {
        "dataset_version": dataset.get("version"),
        "dataset_path": str(dataset_path.relative_to(ROOT)) if dataset_path.is_relative_to(ROOT) else str(dataset_path),
        "dataset_questions_sha256": digest,
        "held_out_frozen_verified": bool(dataset.get("held_out_frozen") and dataset.get("frozen_questions_sha256") == digest),
        "split": split,
        "questions": len(questions),
        "signature_scenario_questions": len(signature_questions),
        "embedding_model_initialization_and_first_query_ms": round(embedding_cold_ms, 3),
        "reranker_initialization_and_first_pair_ms": round(reranker_cold_ms, 3) if reranker_cold_ms is not None else None,
        "reranker_device": reranker.metadata.device if reranker is not None else None,
        "reranker_batch_size": reranker.metadata.batch_size if reranker is not None else None,
        "bm25_cold_build_ms": round(sparse_cold_build_ms, 3),
        "metric_definitions": {
            "document": "Unique logical document IDs in rank order; precision denominator is k; recall denominator is expected document IDs.",
            "evidence_span": "A source span is relevant only when logical document ID, exact version, page range, and normalized evidence_exact substring all match one returned child passage. Source clause labels are retained; an enclosing chunk clause ID does not override exact quoted evidence.",
            "unanswerable": "Returned candidates are measured as false-positive candidates; no method is described as abstaining.",
        },
        "methods": outputs,
        "signature_scenarios": signature,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("development", "held_out", "all"), default="held_out")
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--methods", nargs="+", choices=METHODS, default=METHODS)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    result = evaluate(arguments.split, dataset_path=arguments.dataset, selected_methods=tuple(arguments.methods))
    rendered = json.dumps(result, indent=2)
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered + "\n")
    print(rendered)


if __name__ == "__main__":
    main()
