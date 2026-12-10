from app.providers.embedding import EmbeddingMetadata, EmbeddingResult
from app.retrieval.bm25 import BM25Index
from app.retrieval.tokenization import tokenize


class MockProvider:
    metadata = EmbeddingMetadata("mock", "test", "test", 3, 8, "cpu")
    def embed_query(self, text): return EmbeddingResult((1.0, 0.0, 0.0), len(text.split()), self.metadata)
    def embed_documents(self, texts): return [EmbeddingResult((1.0, 0.0, 0.0), len(x.split()), self.metadata) for x in texts]

def test_identifier_tokenization_preserves_enterprise_ids():
    assert "s014" in tokenize("S014")
    assert "sku023" in tokenize("SKU023")
    assert "sh0001" in tokenize("SH0001")

def test_bm25_exact_identifier_ranks_matching_document():
    index = BM25Index([("a", "supplier S014 delayed delivery"), ("b", "supplier S021 contract")])
    hits = index.search("S014", top_k=2)
    assert hits and hits[0].chunk_id == "a"

def test_bm25_empty_query_and_top_k():
    index = BM25Index([("a", "delivery")])
    assert index.search("", 20) == []
    assert len(index.search("delivery", 100)) == 1

def test_mock_embedding_batch_metadata():
    provider = MockProvider()
    result = provider.embed_documents(["one", "two"])
    assert len(result) == 2 and all(len(x.values) == 3 for x in result)
