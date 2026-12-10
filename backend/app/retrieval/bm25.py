"""Small, safe BM25 implementation with enterprise identifier tokenization."""
# ruff: noqa: E701,E702
import math
from dataclasses import dataclass

from app.retrieval.tokenization import TOKENIZER_VERSION, tokenize


@dataclass(frozen=True)
class BM25Hit:
    chunk_id: str
    score: float

class BM25Index:
    def __init__(self, documents: list[tuple[str, str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tokenizer_version = TOKENIZER_VERSION
        self.documents = documents
        self.tokens = [tokenize(text) for _, text in documents]
        self.lengths = [len(x) for x in self.tokens]
        self.avgdl = sum(self.lengths) / len(self.lengths) if self.lengths else 0.0
        self.df: dict[str, int] = {}
        for terms in self.tokens:
            for term in set(terms): self.df[term] = self.df.get(term, 0) + 1

    @property
    def vocabulary_size(self) -> int: return len(self.df)

    def search(self, query: str, top_k: int = 20) -> list[BM25Hit]:
        qterms = tokenize(query)
        if not qterms or not self.documents: return []
        n = len(self.documents); hits: list[BM25Hit] = []
        for i, terms in enumerate(self.tokens):
            tf: dict[str, int] = {}
            for term in terms: tf[term] = tf.get(term, 0) + 1
            score = 0.0
            for term in qterms:
                if term not in tf: continue
                df = self.df[term]
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                norm = tf[term] * (self.k1 + 1) / (tf[term] + self.k1 * (1 - self.b + self.b * (len(terms) / self.avgdl if self.avgdl else 0)))
                score += idf * norm
            if score > 0: hits.append(BM25Hit(self.documents[i][0], score))
        return sorted(hits, key=lambda x: (-x.score, x.chunk_id))[:max(1, min(top_k, 100))]
