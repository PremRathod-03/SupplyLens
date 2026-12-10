"""Versioned document metadata context for retrieval indexing."""

import re
from typing import Any

DOCUMENT_CONTEXT_VERSION = "document-metadata-context-v1"

# Quantity lines can be mistaken for numbered PO/invoice section headings.
# Their extracted table rows preserve the correct product/amount association.
FINANCIAL_HEADING_EXCLUSION_SQL = """NOT (
    d.document_type IN ('PURCHASE_ORDER', 'INVOICE')
    AND coalesce(c.section_title, '') ~* '^[0-9]+[[:space:]]+each[[:space:]]+x[[:space:]]+INR([[:space:]]|$)'
)"""

_WHITESPACE = re.compile(r"\s+")


def _field(value: Any) -> str:
    if value is None:
        return ""
    return _WHITESPACE.sub(" ", str(value)).strip()[:180]


def document_context(row: dict[str, Any]) -> str:
    """Build a compact prefix from canonical document and section metadata."""
    fields = (
        ("Document", row.get("document_logical_id")),
        ("Type", row.get("document_type")),
        ("Supplier ID", row.get("supplier_id")),
        ("Supplier", row.get("supplier_name")),
        ("Section", row.get("section_title")),
        ("Clause", row.get("clause_id")),
    )
    return "; ".join(
        f"{label}: {value}" for label, raw in fields if (value := _field(raw))
    )


def document_embedding_input(row: dict[str, Any]) -> str:
    """Prefix model input while retaining exact source text after a delimiter."""
    context = document_context(row)
    source = str(row["text"])
    return f"{context}\nSource passage:\n{source}" if context else source


def document_search_input(row: dict[str, Any]) -> str:
    """Index canonical context alongside, but separately from, source evidence."""
    context = document_context(row)
    source = str(row["text"])
    return f"{context} {source}" if context else source
