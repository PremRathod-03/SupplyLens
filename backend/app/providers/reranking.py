"""Typed boundary for local query/passage reranking."""

from dataclasses import dataclass
from typing import Protocol, Sequence


@dataclass(frozen=True)
class RerankerMetadata:
    model_name: str
    model_revision: str
    tokenizer_revision: str
    max_tokens: int
    device: str
    batch_size: int
    score_kind: str = "raw_relevance_logit"


@dataclass(frozen=True)
class RerankerScore:
    raw_relevance_logit: float
    token_count: int
    metadata: RerankerMetadata


class Reranker(Protocol):
    @property
    def metadata(self) -> RerankerMetadata: ...

    def rerank(
        self,
        query: str,
        passages: Sequence[str],
        *,
        timeout_seconds: float | None = None,
    ) -> list[RerankerScore]: ...

    def score_pairs(
        self,
        query: str,
        passages: Sequence[str],
        timeout_seconds: float | None = None,
    ) -> list[float]: ...
