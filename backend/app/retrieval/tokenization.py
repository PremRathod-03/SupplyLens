"""Stable tokenization shared by BM25 and retrieval diagnostics."""
import re

TOKENIZER_VERSION = "enterprise-identifier-v1"
TOKEN_RE = re.compile(r"[A-Za-z]+\d+[A-Za-z\d]*|\d+(?:[.,]\d+)?|[A-Za-z]+")

def tokenize(text: str) -> list[str]:
    return [m.group(0).casefold() for m in TOKEN_RE.finditer(text)]
