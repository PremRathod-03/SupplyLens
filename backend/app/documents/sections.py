import re
from typing import TypedDict

HEADING = re.compile(r"^(\d+(?:\.\d+)*\s+.+|(?:Supplier|Invoice|Purchase order|Total|Subtotal|Payment terms|Delivery obligations.*|Commercial remedies.*|Invoice summary).*)$", re.I)
CLAUSE = re.compile(r"^(\d+(?:\.\d+)*)\s+")

class Section(TypedDict):
    title: str
    clause_id: str | None
    lines: list[str]

def identify_sections(text: str, document_type: str) -> list[Section]:
    sections: list[Section] = []
    current: Section | None = None
    for line in text.splitlines():
        match = CLAUSE.match(line.strip())
        if HEADING.match(line.strip()):
            current = {"title": line.strip(), "clause_id": match.group(1) if match else None, "lines": []}
            sections.append(current)
        elif current is None:
            current = {"title": "Document header", "clause_id": None, "lines": []}
            sections.append(current)
        if line.strip():
            current["lines"].append(line.strip())
    return sections
