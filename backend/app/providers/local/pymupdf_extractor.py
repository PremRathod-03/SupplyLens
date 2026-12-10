import hashlib
import time
from io import BytesIO

import pymupdf as fitz

from app.providers.extraction import ExtractedBlock, ExtractedPage, ExtractionResult

VERSION = "pymupdf-2.2-table-v2"


class PyMuPDFExtractor:
    def extract(self, data: bytes, checksum: str) -> ExtractionResult:
        if hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError("Storage checksum mismatch")
        started = time.perf_counter()
        pages: list[ExtractedPage] = []
        tables: list[dict] = []
        document = fitz.open(stream=BytesIO(data), filetype="pdf")
        try:
            for page_index in range(len(document)):
                page = document[page_index]
                page_number = page_index + 1
                raw = page.get_text("text")
                blocks: list[ExtractedBlock] = []
                for block_index, block in enumerate(page.get_text("dict")["blocks"]):
                    if "lines" not in block:
                        continue
                    spans = [span for line in block["lines"] for span in line["spans"]]
                    text = "".join(span["text"] for span in spans).strip()
                    if not text:
                        continue
                    bbox = tuple(float(value) for value in block["bbox"])
                    bbox = (bbox[0], bbox[1], bbox[2], bbox[3])
                    blocks.append(ExtractedBlock(
                        page_number, block_index, text, bbox,
                        max((float(span["size"]) for span in spans), default=None),
                        0,
                    ))
                blocks.sort(key=lambda item: (round(item.bbox[1], 2), round(item.bbox[0], 2), item.block_index))
                blocks = [ExtractedBlock(b.page, b.block_index, b.text, b.bbox, b.font_size, order)
                          for order, b in enumerate(blocks)]
                warnings: list[str] = []
                status = "EXTRACTED" if raw.strip() else "OCR_REQUIRED"
                if status == "OCR_REQUIRED":
                    warnings.append("No native text found; OCR is not implemented")
                pages.append(ExtractedPage(page_number, float(page.rect.width), float(page.rect.height),
                                           raw, tuple(blocks), tuple(warnings), status))
                tables.extend(_table_candidates(page, page_number))
        finally:
            document.close()
        overall = "EXTRACTED" if pages and all(p.status == "EXTRACTED" for p in pages) else "PARTIAL"
        if not pages:
            overall = "FAILED"
        return ExtractionResult(checksum, "PyMuPDF", VERSION, tuple(pages), tuple(tables),
                                tuple(w for p in pages for w in p.warnings) + ((overall,) if overall == "FAILED" else ()),
                                round((time.perf_counter() - started) * 1000))


def _table_candidates(page: fitz.Page, page_number: int) -> list[dict]:
    finder = getattr(page, "find_tables", None)
    if finder is None:
        return _text_table_candidate(page, page_number)
    try:
        found = finder()
        result = []
        for index, table in enumerate(found.tables):
            result.append({
                "table_id": f"p{page_number}-t{index + 1}",
                "page": page_number,
                "bbox": list(table.bbox),
                "headers": list(table.header.names or []),
                "rows": [list(row) for row in table.extract()],
            })
        return result or _text_table_candidate(page, page_number)
    except Exception:
        return _text_table_candidate(page, page_number)


def _text_table_candidate(page: fitz.Page, page_number: int) -> list[dict]:
    """Fallback for the deterministic ReportLab template when native table detection is unavailable."""
    lines = [line.strip() for line in page.get_text("text").splitlines()]
    rows = []
    for index, line in enumerate(lines):
        if " x INR " in line and " = " in line and index > 0:
            rows.append([lines[index - 2] if index >= 2 else "", lines[index - 1], line])
    if not rows:
        return []
    return [{"table_id": f"p{page_number}-t1", "page": page_number,
             "bbox": [0, 0, float(page.rect.width), float(page.rect.height)],
             "headers": ["Line reference", "Product", "Quantity and amount"], "rows": rows}]
