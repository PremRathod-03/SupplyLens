import hashlib
import re
from dataclasses import dataclass
from uuid import NAMESPACE_URL, uuid5

TOKENIZER = "provisional-whitespace-v1"
CONFIG_VERSION = "parent-child-1.0"
CHILD_TARGET = 400
CHILD_MAX = 500
CHILD_OVERLAP = 60
PARENT_MAX = 1200


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    chunk_type: str
    parent_chunk_id: str | None
    sequence: int
    section_title: str
    clause_id: str | None
    text: str
    token_count: int
    page_start: int
    page_end: int
    raw_refs: list[dict]
    table_ref: str | None = None


def token_count(text: str) -> int:
    return len(re.findall(r"\S+", text))


def chunk_sections(document_id: str, version: int, sections: list[dict], page: int = 1,
                   processing_version: str = "default") -> list[Chunk]:
    result: list[Chunk] = []
    sequence = 0
    for section in sections:
        text = "\n".join(section["lines"]).strip()
        if not text:
            continue
        words = text.split()
        parent_words = [words[i:i + PARENT_MAX] for i in range(0, len(words), PARENT_MAX)]
        for parent_part in parent_words:
            parent_text = " ".join(parent_part)
            parent_id = str(uuid5(NAMESPACE_URL, f"{document_id}:{version}:{processing_version}:{CONFIG_VERSION}:PARENT:{sequence}:{hashlib.sha256(parent_text.encode()).hexdigest()}"))
            result.append(Chunk(parent_id, "PARENT", None, sequence, section["title"], section["clause_id"], parent_text,
                                token_count(parent_text), page, page, [{"page": page, "block": 0}]))
            sequence += 1
            step = max(1, CHILD_MAX - CHILD_OVERLAP)
            child_parts = [parent_part[i:i + CHILD_MAX] for i in range(0, len(parent_part), step)]
            for child_part in child_parts:
                child_text = " ".join(child_part)
                child_id = str(uuid5(NAMESPACE_URL, f"{parent_id}:{processing_version}:CHILD:{sequence}:{hashlib.sha256(child_text.encode()).hexdigest()}"))
                result.append(Chunk(child_id, "CHILD", parent_id, sequence, section["title"], section["clause_id"], child_text,
                                    token_count(child_text), page, page, [{"page": page, "block": 0}]))
                sequence += 1
    return result
