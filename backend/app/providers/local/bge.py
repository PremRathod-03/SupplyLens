"""CPU-first BGE adapter. Model loading is lazy so API startup stays cheap."""
import math
import os
from collections.abc import Sequence
from typing import Any

from app.providers.embedding import EmbeddingMetadata, EmbeddingResult

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MODEL_REVISION = os.getenv("SUPPLYLENS_BGE_REVISION", "main")

class BGEEmbeddingProvider:
    def __init__(self, device: str = "cpu", batch_size: int = 8, model_name: str = MODEL_NAME):
        self._device = device
        self._batch_size = max(1, min(batch_size, 16))
        self._model_name = model_name
        self._tokenizer: Any = None
        self._model: Any = None
        self._metadata = EmbeddingMetadata(model_name, MODEL_REVISION, MODEL_REVISION, 384, 512, device)

    @property
    def metadata(self) -> EmbeddingMetadata:
        return self._metadata

    def _load(self) -> None:
        if self._model is not None:
            return
        from transformers import AutoModel, AutoTokenizer
        self._tokenizer = AutoTokenizer.from_pretrained(self._model_name, revision=MODEL_REVISION)
        self._model = AutoModel.from_pretrained(self._model_name, revision=MODEL_REVISION).to(self._device)
        self._model.eval()
        self._metadata = EmbeddingMetadata(self._model_name, MODEL_REVISION, MODEL_REVISION,
                                           int(self._model.config.hidden_size), 512, self._device)

    def embed_query(self, text: str) -> EmbeddingResult:
        return self.embed_documents([text], query=True)[0]

    def embed_documents(self, texts: Sequence[str], query: bool = False) -> list[EmbeddingResult]:
        self._load()
        import torch
        values: list[EmbeddingResult] = []
        for start in range(0, len(texts), self._batch_size):
            batch = list(texts[start:start + self._batch_size])
            # BGE's documented query instruction is applied only to queries.
            encoded_text = [("Represent this sentence for searching relevant passages: " + x) if query else x for x in batch]
            encoded = self._tokenizer(encoded_text, padding=True, truncation=False, return_tensors="pt")
            lengths = encoded["attention_mask"].sum(dim=1).tolist()
            if any(int(length) > self._metadata.max_tokens for length in lengths):
                raise ValueError("embedding input exceeds verified BGE token limit; rechunk required")
            encoded = {k: v.to(self._device) for k, v in encoded.items()}
            with torch.no_grad():
                output = self._model(**encoded).last_hidden_state
                mask = encoded["attention_mask"].unsqueeze(-1).expand(output.size()).float()
                pooled = (output * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
                pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
            for vector, length in zip(pooled.cpu().tolist(), lengths):
                if not vector or not all(math.isfinite(float(x)) for x in vector):
                    raise ValueError("embedding contains non-finite values")
                values.append(EmbeddingResult(tuple(float(x) for x in vector), int(length), self._metadata))
        return values
