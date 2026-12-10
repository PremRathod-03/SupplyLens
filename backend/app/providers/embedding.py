"""Typed embedding provider boundary used by dense indexing and retrieval."""
from dataclasses import dataclass
from typing import Protocol, Sequence


@dataclass(frozen=True)
class EmbeddingMetadata:
    model_name: str
    model_revision: str
    tokenizer_revision: str
    dimensions: int
    max_tokens: int
    device: str
    normalization: str = "l2"
    pooling: str = "cls"
    query_instruction: str = ""
    document_context_version: str = ""
    embedding_config: str = ""
    configuration_digest: str = ""

@dataclass(frozen=True)
class EmbeddingResult:
    values: tuple[float, ...]
    token_count: int
    metadata: EmbeddingMetadata

class EmbeddingProvider(Protocol):
    @property
    def metadata(self) -> EmbeddingMetadata: ...
    def embed_query(self, text: str) -> EmbeddingResult: ...
    def embed_documents(self, texts: Sequence[str]) -> list[EmbeddingResult]: ...
