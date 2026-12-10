from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ExtractedBlock:
    page: int
    block_index: int
    text: str
    bbox: tuple[float, float, float, float]
    font_size: float | None
    reading_order: int


@dataclass(frozen=True)
class ExtractedPage:
    page: int
    width: float
    height: float
    raw_text: str
    blocks: tuple[ExtractedBlock, ...]
    warnings: tuple[str, ...]
    status: str


@dataclass(frozen=True)
class ExtractionResult:
    checksum: str
    extractor_name: str
    extractor_version: str
    pages: tuple[ExtractedPage, ...]
    tables: tuple[dict, ...]
    warnings: tuple[str, ...]
    duration_ms: int


class ExtractionProvider(Protocol):
    def extract(self, data: bytes, checksum: str) -> ExtractionResult: ...
