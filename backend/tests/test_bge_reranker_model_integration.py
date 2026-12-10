"""Focused real CPU inference check for the pinned Phase 4D cross-encoder."""

import pytest

from app.providers.local.bge_reranker import (
    MODEL_NAME,
    MODEL_REVISION,
    BGEReranker,
)

pytestmark = pytest.mark.model_integration


def test_pinned_reranker_prefers_relevant_clause_and_rejects_overflow():
    provider = BGEReranker(device="cpu", batch_size=2)
    query = "What notice period applies to an expected S014 delivery delay?"
    passages = [
        "Document: Contract CT014\nSupplier: S014\nClause: 2\nExact source evidence:\n"
        "Notify Arbor within 24 hours of an expected delivery delay.",
        "Document: Contract CT021\nSupplier: S021\nClause: 3\nExact source evidence:\n"
        "Payment terms Net 60 days.",
    ]
    scores = provider.score_pairs(query, passages, timeout_seconds=120.0)

    assert len(scores) == 2
    assert scores[0] > scores[1]
    assert provider.metadata.model_name == MODEL_NAME
    assert provider.metadata.model_revision == MODEL_REVISION
    assert provider.metadata.device == "cpu"
    assert provider.metadata.max_tokens == 512
    with pytest.raises(ValueError, match="exceeds the verified token limit"):
        provider.score_pairs(query, ["source evidence " * 600], timeout_seconds=120.0)
