"""Real pinned-model comparison against the official Sentence Transformers path."""

import numpy as np
import pytest
from sentence_transformers import SentenceTransformer
from transformers import AutoConfig, AutoTokenizer

from app.providers.local.bge import (
    EMBEDDING_CONFIG,
    MODEL_NAME,
    MODEL_REVISION,
    QUERY_INSTRUCTION,
    BGEEmbeddingProvider,
)

pytestmark = pytest.mark.model_integration


def test_pinned_bge_cls_normalization_matches_sentence_transformers_and_rejects_overflow():
    query = "What are S014's delivery delay notification obligations?"
    passage = "Notify Arbor within 24 hours of an expected delivery delay."
    started_provider = BGEEmbeddingProvider(device="cpu", batch_size=2)
    actual_doc, actual_query = started_provider.embed_documents([passage])[0], started_provider.embed_query(query)

    sentence_model = SentenceTransformer(
        MODEL_NAME,
        revision=MODEL_REVISION,
        device="cpu",
    )
    expected = sentence_model.encode(
        [passage, QUERY_INSTRUCTION + query],
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    assert np.allclose(actual_doc.values, expected[0], atol=2e-5, rtol=2e-5)
    assert np.allclose(actual_query.values, expected[1], atol=2e-5, rtol=2e-5)
    assert actual_doc.metadata.model_revision == MODEL_REVISION
    assert actual_query.metadata.tokenizer_revision == MODEL_REVISION
    assert actual_query.metadata.dimensions == 384
    assert actual_query.metadata.max_tokens == 512
    assert actual_query.metadata.pooling == "cls"
    assert actual_query.metadata.embedding_config == EMBEDDING_CONFIG
    assert actual_doc.token_count > 2  # the tokenizer count includes special tokens

    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, revision=MODEL_REVISION)
    model_config = AutoConfig.from_pretrained(MODEL_NAME, revision=MODEL_REVISION)
    assert tokenizer.model_max_length == 512
    assert model_config.max_position_embeddings == 512
    with pytest.raises(ValueError, match="token limit"):
        started_provider.embed_documents(["delivery " * 600])
