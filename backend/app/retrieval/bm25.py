"""Deterministic BM25 scorer and bounded, version-aware in-memory cache."""

import json
import math
from collections import OrderedDict
from dataclasses import dataclass
from threading import RLock
from typing import Any, Callable

from app.retrieval.context import document_search_input
from app.retrieval.tokenization import TOKENIZER_VERSION, tokenize


@dataclass(frozen=True)
class BM25Hit:
    chunk_id: str
    score: float


class BM25Index:
    def __init__(
        self,
        documents: list[tuple[str, str]],
        k1: float = 1.5,
        b: float = 0.75,
    ):
        self.k1 = k1
        self.b = b
        self.tokenizer_version = TOKENIZER_VERSION
        self.documents = documents
        self.tokens = [tokenize(value) for _, value in documents]
        self.lengths = [len(value) for value in self.tokens]
        self.avgdl = sum(self.lengths) / len(self.lengths) if self.lengths else 0.0
        self.term_frequencies: list[dict[str, int]] = []
        self.document_frequencies: dict[str, int] = {}
        for terms in self.tokens:
            frequencies: dict[str, int] = {}
            for term in terms:
                frequencies[term] = frequencies.get(term, 0) + 1
            self.term_frequencies.append(frequencies)
            for term in frequencies:
                self.document_frequencies[term] = (
                    self.document_frequencies.get(term, 0) + 1
                )

    @property
    def vocabulary_size(self) -> int:
        return len(self.document_frequencies)

    def search(self, query: str, top_k: int = 20) -> list[BM25Hit]:
        query_terms = tokenize(query)
        if not query_terms or not self.documents:
            return []
        count = len(self.documents)
        hits: list[BM25Hit] = []
        for index, frequencies in enumerate(self.term_frequencies):
            score = 0.0
            for term in query_terms:
                term_frequency = frequencies.get(term, 0)
                if not term_frequency:
                    continue
                document_frequency = self.document_frequencies[term]
                idf = math.log(
                    1 + (count - document_frequency + 0.5) / (document_frequency + 0.5)
                )
                length_norm = 1 - self.b + self.b * (
                    self.lengths[index] / self.avgdl if self.avgdl else 0
                )
                score += idf * (
                    term_frequency * (self.k1 + 1)
                    / (term_frequency + self.k1 * length_norm)
                )
            if score > 0:
                hits.append(BM25Hit(self.documents[index][0], score))
        return sorted(hits, key=lambda hit: (-hit.score, hit.chunk_id))[: max(1, min(top_k, 100))]


@dataclass
class CachedBM25:
    index: BM25Index
    rows_by_id: dict[str, dict[str, Any]]


class BM25IndexCache:
    """LRU cache partitioned by scope and filters, refreshed by corpus fingerprint."""

    def __init__(self, max_entries: int = 3, max_documents: int = 10_000):
        self.max_entries = max_entries
        self.max_documents = max_documents
        self._cache: OrderedDict[tuple[str, str, str], CachedBM25] = OrderedDict()
        self._lock = RLock()

    def get_or_build(
        self,
        scope: str,
        filters: dict[str, str] | None,
        fingerprint: str,
        builder: Callable[[], list[dict[str, Any]]],
    ) -> tuple[CachedBM25, bool]:
        filter_key = json.dumps(filters or {}, sort_keys=True, separators=(",", ":"))
        base_key = (scope, filter_key)
        key = (*base_key, fingerprint)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                return cached, True

            rows = builder()
            cached_value = CachedBM25(
                BM25Index(
                    [
                        (str(row["chunk_id"]), document_search_input(row))
                        for row in rows
                    ]
                ),
                {str(row["chunk_id"]): row for row in rows},
            )
            # A new fingerprint replaces older versions for this exact scope/filter.
            for stale_key in [candidate for candidate in self._cache if candidate[:2] == base_key]:
                del self._cache[stale_key]
            if len(rows) <= self.max_documents and self.max_entries > 0:
                self._cache[key] = cached_value
                while len(self._cache) > self.max_entries:
                    self._cache.popitem(last=False)
            return cached_value, False


bm25_cache = BM25IndexCache()
