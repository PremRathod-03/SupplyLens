"""Run independent dense and BM25 document retrieval baselines."""

import argparse
import json
import math
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from typing import Any

from app.config import Settings
from app.db.connections import Connections
from app.providers.local.bge import BGEEmbeddingProvider
from app.retrieval.service import dense_search, sparse_search

ROOT = Path(__file__).resolve().parents[3]
DATASET = ROOT / "evals" / "retrieval-baseline.json"


def _unique_documents(results: list[dict[str, Any]]) -> list[str]:
    ordered: list[str] = []
    for result in results:
        logical_id = str(result["chunk"]["document_logical_id"])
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


def _metrics(rows: list[dict[str, Any]]) -> dict[str, float | int]:
    answerable = [row for row in rows if row["expected_document_ids"]]
    if not answerable:
        return {"answerable_questions": 0}
    metrics: dict[str, float | int] = {"answerable_questions": len(answerable)}
    for cutoff in (5, 10, 20):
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
    metrics["ndcg@10"] = mean(
        _ndcg(row["retrieved_document_ids"], set(row["expected_document_ids"]))
        for row in answerable
    )
    return metrics


def _percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(quantile * len(ordered)) - 1)
    return ordered[index]


def evaluate(split: str) -> dict[str, Any]:
    dataset = json.loads(DATASET.read_text())
    questions = [
        question
        for question in dataset["questions"]
        if split == "all" or question["split"] == split
    ]
    if not questions:
        raise ValueError(f"no evaluation questions found for split {split}")

    connections = Connections(Settings())
    provider = BGEEmbeddingProvider(device="cpu")
    cold_started = perf_counter()
    provider.embed_query("Cold initialization measurement")
    cold_initialization_ms = (perf_counter() - cold_started) * 1000

    sparse_build_started = perf_counter()
    with connections.sql.connect() as db:
        sparse_search(db, "delivery notice warmup", 20, "LOCAL_DEMO")
    sparse_cold_build_ms = (perf_counter() - sparse_build_started) * 1000

    details: dict[str, list[dict[str, Any]]] = {"Dense": [], "BM25": []}
    latencies: dict[str, list[float]] = {"Dense": [], "BM25": []}
    for question in questions:
        filters = question.get("filters")
        expected = list(question["expected_document_ids"])
        for method in ("Dense", "BM25"):
            started = perf_counter()
            with connections.sql.connect() as db:
                if method == "Dense":
                    result = dense_search(
                        db,
                        provider,
                        question["query"],
                        20,
                        question["access_scope"],
                        filters,
                    )
                else:
                    result = sparse_search(
                        db,
                        question["query"],
                        20,
                        question["access_scope"],
                        filters,
                    )
            latency = (perf_counter() - started) * 1000
            latencies[method].append(latency)
            hit_rows = result["scores"]
            retrieved_ids = _unique_documents(hit_rows)
            details[method].append({
                "question_id": question["question_id"],
                "split": question["split"],
                "category": question["category"],
                "query": question["query"],
                "expected_document_ids": expected,
                "retrieved_document_ids": retrieved_ids,
                "latency_ms": round(latency, 3),
                "hits": [
                    {
                        "rank": hit["rank"],
                        "document_id": hit["chunk"]["document_logical_id"],
                        "version": hit["chunk"]["document_version"],
                        "page_start": hit["chunk"]["page_start"],
                        "page_end": hit["chunk"]["page_end"],
                        "clause_id": hit["chunk"].get("clause_id"),
                        "score": round(float(hit["score"]), 6),
                        "evidence": hit["chunk"]["text"],
                    }
                    for hit in hit_rows[:5]
                ],
                "index": result["index"],
            })
    connections.close()

    outputs: dict[str, Any] = {}
    for method, rows in details.items():
        answerable = [row for row in rows if row["expected_document_ids"]]
        unanswerable = [row for row in rows if not row["expected_document_ids"]]
        category_metrics = {}
        for category in sorted({row["category"] for row in answerable}):
            category_metrics[category] = _metrics(
                [row for row in answerable if row["category"] == category]
            )
        times = latencies[method]
        outputs[method] = {
            "metrics": _metrics(answerable),
            "category_metrics": category_metrics,
            "unanswerable": {
                "questions": len(unanswerable),
                "any_result_count": sum(bool(row["hits"]) for row in unanswerable),
                "mean_results_at_5": mean(
                    min(len(row["hits"]), 5) for row in unanswerable
                ) if unanswerable else None,
            },
            "latency_ms": {
                "warm_request_count": len(times),
                "p50": round(median(times), 3),
                "p95": round(_percentile(times, 0.95) or 0.0, 3),
            },
            "questions": rows,
        }
    return {
        "dataset_version": dataset["version"],
        "split": split,
        "questions": len(questions),
        "cold_model_initialization_and_first_query_ms": round(cold_initialization_ms, 3),
        "sparse_cold_index_build_ms": round(sparse_cold_build_ms, 3),
        "metric_definition": "Document-level rankings deduplicate logical document IDs in the first 20 returned child hits; Precision@k divides relevant unique documents in first k by k; Recall@k divides by expected document count; MRR uses first relevant unique document rank; nDCG uses binary relevance; empty-ground-truth queries are reported separately.",
        "methods": outputs,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("development", "held_out", "all"), default="held_out")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    result = evaluate(arguments.split)
    rendered = json.dumps(result, indent=2)
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered + "\n")
    print(rendered)


if __name__ == "__main__":
    main()
