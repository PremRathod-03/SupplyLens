"""CPU-first BGE adapter matching the pinned Sentence Transformers model card."""

import hashlib
import json
import math
from collections.abc import Sequence
from typing import Any

from app.providers.embedding import EmbeddingMetadata, EmbeddingResult
from app.retrieval.context import DOCUMENT_CONTEXT_VERSION

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MODEL_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "
POOLING_STRATEGY = "cls"
NORMALIZATION = "l2"
MAX_TOKENS = 512
CHUNK_CONFIG = "parent-child-1.0"
_CONFIG = {
    "model": MODEL_NAME,
    "revision": MODEL_REVISION,
    "tokenizer_revision": MODEL_REVISION,
    "pooling": POOLING_STRATEGY,
    "normalization": NORMALIZATION,
    "query_instruction": QUERY_INSTRUCTION,
    "document_context": DOCUMENT_CONTEXT_VERSION,
    "max_tokens": MAX_TOKENS,
    "dimension": 384,
}
CONFIG_DIGEST = hashlib.sha256(json.dumps(_CONFIG, sort_keys=True).encode()).hexdigest()
EMBEDDING_CONFIG = f"bge-small-en-v1.5-cls-l2-qv1-mcv1-{CONFIG_DIGEST[:12]}"


def cls_pool(last_hidden_state: Any) -> Any:
    """Return first-token embeddings, the official BGE Transformers pooling."""
    return last_hidden_state[:, 0]


class BGEEmbeddingProvider:
    def __init__(self, device: str = "cpu", batch_size: int = 8):
        self._device = device
        self._batch_size = max(1, min(batch_size, 16))
        self._tokenizer: Any = None
        self._model: Any = None
        self._metadata = EmbeddingMetadata(
            model_name=MODEL_NAME,
            model_revision=MODEL_REVISION,
            tokenizer_revision=MODEL_REVISION,
            dimensions=384,
            max_tokens=MAX_TOKENS,
            device=device,
            normalization=NORMALIZATION,
            pooling=POOLING_STRATEGY,
            query_instruction=QUERY_INSTRUCTION,
            document_context_version=DOCUMENT_CONTEXT_VERSION,
            embedding_config=EMBEDDING_CONFIG,
            configuration_digest=CONFIG_DIGEST,
        )

    @property
    def metadata(self) -> EmbeddingMetadata:
        return self._metadata

    def _load(self) -> None:
        if self._model is not None:
            return
        from transformers import AutoModel, AutoTokenizer

        self._tokenizer = AutoTokenizer.from_pretrained(
            MODEL_NAME, revision=MODEL_REVISION
        )
        self._model = AutoModel.from_pretrained(
            MODEL_NAME, revision=MODEL_REVISION
        ).to(self._device)
        self._model.eval()
        model_limit = int(self._model.config.max_position_embeddings)
        tokenizer_limit = int(self._tokenizer.model_max_length)
        effective_limit = min(MAX_TOKENS, model_limit, tokenizer_limit)
        if effective_limit != MAX_TOKENS:
            raise RuntimeError("pinned BGE effective token limit differs from verified 512")
        dimensions = int(self._model.config.hidden_size)
        if dimensions != 384:
            raise RuntimeError("pinned BGE dimensionality differs from verified 384")
        self._metadata = EmbeddingMetadata(
            model_name=MODEL_NAME,
            model_revision=MODEL_REVISION,
            tokenizer_revision=MODEL_REVISION,
            dimensions=dimensions,
            max_tokens=effective_limit,
            device=self._device,
            normalization=NORMALIZATION,
            pooling=POOLING_STRATEGY,
            query_instruction=QUERY_INSTRUCTION,
            document_context_version=DOCUMENT_CONTEXT_VERSION,
            embedding_config=EMBEDDING_CONFIG,
            configuration_digest=CONFIG_DIGEST,
        )

    def embed_query(self, text: str) -> EmbeddingResult:
        return self.embed_documents([text], query=True)[0]

    def embed_documents(
        self, texts: Sequence[str], query: bool = False
    ) -> list[EmbeddingResult]:
        if not texts:
            return []
        self._load()
        import torch

        results: list[EmbeddingResult] = []
        for start in range(0, len(texts), self._batch_size):
            batch = list(texts[start : start + self._batch_size])
            model_inputs = [
                QUERY_INSTRUCTION + value if query else value for value in batch
            ]
            encoded = self._tokenizer(
                model_inputs,
                padding=True,
                truncation=False,
                return_tensors="pt",
            )
            token_counts = [int(value) for value in encoded["attention_mask"].sum(1)]
            if any(value > self._metadata.max_tokens for value in token_counts):
                raise ValueError(
                    "embedding input exceeds verified BGE token limit; rechunk required"
                )
            encoded = {key: value.to(self._device) for key, value in encoded.items()}
            with torch.inference_mode():
                output = self._model(**encoded).last_hidden_state
                pooled = torch.nn.functional.normalize(cls_pool(output), p=2, dim=1)
            for vector, token_count in zip(pooled.cpu().tolist(), token_counts):
                values = tuple(float(value) for value in vector)
                if len(values) != self._metadata.dimensions:
                    raise ValueError("embedding dimensionality mismatch")
                if not all(math.isfinite(value) for value in values):
                    raise ValueError("embedding contains non-finite values")
                norm = math.sqrt(sum(value * value for value in values))
                if not math.isclose(norm, 1.0, rel_tol=1e-5, abs_tol=1e-5):
                    raise ValueError("embedding failed L2 normalization")
                results.append(
                    EmbeddingResult(values, token_count, self._metadata)
                )
        return results
