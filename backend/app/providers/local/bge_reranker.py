"""Pinned, CPU-first adapter for BAAI/bge-reranker-base.

Scores are the model's uncalibrated sequence-classification logits. They are
useful for ordering passages for one query, but are not probabilities and must
not be compared numerically with cosine or BM25 scores.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Sequence
from typing import Any

from app.providers.reranking import RerankerMetadata, RerankerScore

MODEL_NAME = "BAAI/bge-reranker-base"
MODEL_REVISION = "2cfc18c9415c912f9d8155881c133215df768a70"
TOKENIZER_REVISION = MODEL_REVISION
MAX_TOKENS = 512
RERANKER_MODEL_REVISION = MODEL_REVISION
RERANKER_MAX_LENGTH = MAX_TOKENS
DEFAULT_BATCH_SIZE = 2
MAX_BATCH_SIZE = 4
DEFAULT_TIMEOUT_SECONDS = 30.0


class RerankerUnavailableError(RuntimeError):
    """The pinned reranker could not be loaded or used."""


class RerankerTimeoutError(TimeoutError):
    """The reranking deadline elapsed while processing candidate batches."""


class BGEReranker:
    """Lazy local cross-encoder; model loads once per provider instance.

    Timeout is a cooperative end-to-end deadline: it is checked before loading,
    between batches, and immediately after each model call. PyTorch CPU kernels
    cannot be safely interrupted mid-call, so a slow native call is reported as
    timed out once that call returns. Callers should also bound request-level
    concurrency and avoid sharing one provider across an unbounded worker pool.
    """

    def __init__(
        self,
        *,
        device: str = "cpu",
        batch_size: int = DEFAULT_BATCH_SIZE,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if device != "cpu":
            raise ValueError("the verified Phase 4D reranker is CPU-only")
        if batch_size < 1:
            raise ValueError("batch_size must be at least one")
        if timeout_seconds <= 0 or not math.isfinite(timeout_seconds):
            raise ValueError("timeout_seconds must be a finite positive value")
        self._device = device
        self._batch_size = min(batch_size, MAX_BATCH_SIZE)
        self._default_timeout = timeout_seconds
        self._tokenizer: Any = None
        self._model: Any = None
        self._metadata = RerankerMetadata(
            model_name=MODEL_NAME,
            model_revision=MODEL_REVISION,
            tokenizer_revision=TOKENIZER_REVISION,
            max_tokens=MAX_TOKENS,
            device=device,
            batch_size=self._batch_size,
        )
        self._lock = threading.RLock()

    @property
    def metadata(self) -> RerankerMetadata:
        return self._metadata

    def _load(self) -> None:
        if self._model is not None:
            return
        try:
            from transformers import AutoModelForSequenceClassification, AutoTokenizer

            tokenizer = AutoTokenizer.from_pretrained(
                MODEL_NAME,
                revision=TOKENIZER_REVISION,
                use_fast=True,
            )
            model = AutoModelForSequenceClassification.from_pretrained(
                MODEL_NAME,
                revision=MODEL_REVISION,
                use_safetensors=True,
            ).to(self._device)
            model.eval()
            tokenizer_limit = int(tokenizer.model_max_length)
            model_limit = int(model.config.max_position_embeddings)
            effective_limit = min(MAX_TOKENS, tokenizer_limit, model_limit)
            if tokenizer_limit < 1 or effective_limit != MAX_TOKENS:
                raise RuntimeError(
                    "pinned reranker tokenizer/model limit differs from verified 512 tokens"
                )
            if int(model.config.num_labels) != 1:
                raise RuntimeError("pinned reranker must expose one relevance logit")
            self._tokenizer = tokenizer
            self._model = model
            self._metadata = RerankerMetadata(
                model_name=MODEL_NAME,
                model_revision=MODEL_REVISION,
                tokenizer_revision=TOKENIZER_REVISION,
                max_tokens=effective_limit,
                device=self._device,
                batch_size=self._batch_size,
            )
        except Exception as exc:
            self._model = None
            self._tokenizer = None
            raise RerankerUnavailableError(
                "could not load the pinned BAAI/bge-reranker-base model"
            ) from exc

    @staticmethod
    def _check_deadline(deadline: float) -> None:
        if time.monotonic() >= deadline:
            raise RerankerTimeoutError("reranker deadline exceeded")

    def rerank(
        self,
        query: str,
        passages: Sequence[str],
        *,
        timeout_seconds: float | None = None,
    ) -> list[RerankerScore]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be a non-empty string")
        if any(not isinstance(passage, str) for passage in passages):
            raise ValueError("every reranker passage must be a string")
        if not passages:
            return []
        timeout = self._default_timeout if timeout_seconds is None else timeout_seconds
        if timeout <= 0 or not math.isfinite(timeout):
            raise ValueError("timeout_seconds must be a finite positive value")
        deadline = time.monotonic() + timeout

        # Serialize model access so concurrent API requests cannot multiply the
        # configured working set or load duplicate model instances.
        with self._lock:
            self._check_deadline(deadline)
            self._load()
            self._check_deadline(deadline)
            import torch

            results: list[RerankerScore] = []
            for start in range(0, len(passages), self._batch_size):
                self._check_deadline(deadline)
                batch = list(passages[start : start + self._batch_size])
                try:
                    encoded = self._tokenizer(
                        [query] * len(batch),
                        batch,
                        padding=True,
                        truncation=False,
                        return_tensors="pt",
                    )
                    token_counts = [
                        int(value) for value in encoded["attention_mask"].sum(1).tolist()
                    ]
                    if any(value > self._metadata.max_tokens for value in token_counts):
                        raise ValueError(
                            "reranker query/passage pair exceeds the verified token limit; "
                            "shorten contextual metadata or rechunk without dropping evidence"
                        )
                    encoded = {
                        key: value.to(self._device) for key, value in encoded.items()
                    }
                    with torch.inference_mode():
                        logits = self._model(**encoded).logits.reshape(-1).cpu().tolist()
                    self._check_deadline(deadline)
                    if len(logits) != len(batch):
                        raise RerankerUnavailableError(
                            "reranker returned an unexpected number of logits"
                        )
                    for logit, token_count in zip(logits, token_counts, strict=True):
                        numeric_logit = float(logit)
                        if not math.isfinite(numeric_logit):
                            raise RerankerUnavailableError(
                                "reranker produced a non-finite relevance logit"
                            )
                        results.append(
                            RerankerScore(
                                raw_relevance_logit=numeric_logit,
                                token_count=token_count,
                                metadata=self._metadata,
                            )
                        )
                except (ValueError, RerankerTimeoutError, RerankerUnavailableError):
                    raise
                except Exception as exc:
                    raise RerankerUnavailableError(
                        "pinned reranker inference failed"
                    ) from exc
            return results

    def score_pairs(
        self,
        query: str,
        passages: Sequence[str],
        timeout_seconds: float | None = None,
    ) -> list[float]:
        """Return raw logits in input passage order (not calibrated probabilities)."""
        return [
            result.raw_relevance_logit
            for result in self.rerank(
                query, passages, timeout_seconds=timeout_seconds
            )
        ]
