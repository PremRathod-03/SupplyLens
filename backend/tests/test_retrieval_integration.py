import pytest
from sqlalchemy import create_engine, text

from app.config import Settings
from app.providers.local.bge import BGEEmbeddingProvider
from app.retrieval.bm25 import bm25_cache
from app.retrieval.hybrid import hybrid_search
from app.retrieval.service import dense_search, sparse_search

pytestmark = pytest.mark.retrieval_integration


@pytest.fixture(scope="module")
def engine():
    return create_engine(Settings().database_url)


def test_dense_and_sparse_scope_filters_parent_context_and_cache(engine):
    provider = BGEEmbeddingProvider(device="cpu")
    with engine.connect() as db:
        active = db.execute(text("""SELECT count(*) FROM chunk_embeddings e
          JOIN embedding_runs r ON r.embedding_config=e.embedding_config
            AND r.chunk_config=e.chunk_config AND r.is_current AND r.status='EMBEDDED'
          WHERE e.status='EMBEDDED' AND e.access_scope='LOCAL_DEMO'
            AND e.embedding_config=:config"""), {"config": provider.metadata.embedding_config}).scalar_one()
        if active == 0:
            pytest.skip("Requires full corpus embeddings for the pinned BGE configuration")
        document_id = db.execute(text("""SELECT document_id FROM document_versions
          WHERE logical_id='CONTRACT-CT014' AND is_current""")).scalar_one()
        filtered = {"document_id": document_id, "supplier_id": "S014", "document_type": "CONTRACT"}
        dense = dense_search(
            db,
            provider,
            "What delivery delay notice does this supplier agreement require?",
            10,
            "LOCAL_DEMO",
            filtered,
        )
        sparse_first = sparse_search(db, "S014 delivery notification", 10, "LOCAL_DEMO", filtered)
        sparse_second = sparse_search(db, "S014 delivery notification", 10, "LOCAL_DEMO", filtered)
        restricted = sparse_search(db, "S014 delivery notification", 10, "NO_SUCH_SCOPE")

    assert dense["scores"]
    for result in dense["scores"]:
        child = result["chunk"]
        assert child["document_id"] == document_id
        assert child["document_version"] == 1
        if child["parent_chunk_id"]:
            assert result["parent_context"]["chunk_id"] == child["parent_chunk_id"]
            assert result["parent_context"]["document_id"] == child["document_id"]
            assert result["parent_context"]["run_id"] == child["run_id"]
    assert sparse_first["scores"]
    assert sparse_first["index"]["cache_hit"] is False
    assert sparse_second["index"]["cache_hit"] is True
    assert restricted["scores"] == []
    assert restricted["index"]["documents"] == 0


def test_sparse_cache_has_separate_scope_and_refreshes_corpus_version():
    bm25_cache._cache.clear()
    assert bm25_cache.get_or_build(
        "LOCAL_DEMO", {"supplier_id": "S014"}, "run-a", lambda: []
    )[1] is False
    assert bm25_cache.get_or_build(
        "LOCAL_DEMO", {"supplier_id": "S014"}, "run-a", lambda: []
    )[1] is True
    assert bm25_cache.get_or_build(
        "LOCAL_DEMO", {"supplier_id": "S014"}, "run-b", lambda: []
    )[1] is False
    assert bm25_cache.get_or_build(
        "RESTRICTED", {"supplier_id": "S014"}, "run-b", lambda: []
    )[1] is False


def test_metadata_context_disambiguates_contract_clauses_and_financial_lines(engine):
    provider = BGEEmbeddingProvider(device="cpu")
    with engine.connect() as db:
        active = db.execute(text("""SELECT count(*) FROM chunk_embeddings e
          JOIN embedding_runs r ON r.embedding_config=e.embedding_config
            AND r.chunk_config=e.chunk_config AND r.is_current AND r.status='EMBEDDED'
          WHERE e.status='EMBEDDED' AND e.embedding_config=:config"""),
                             {"config": provider.metadata.embedding_config}).scalar_one()
        if active == 0:
            pytest.skip("Requires full corpus embeddings for the versioned metadata context")

        contract_id = db.execute(text("""SELECT document_id FROM document_versions
          WHERE logical_id='CONTRACT-CT014' AND is_current""")).scalar_one()
        contract_filter = {
            "document_id": contract_id,
            "supplier_id": "S014",
            "document_type": "CONTRACT",
        }
        query = "What delivery delay notification does S014 require?"
        dense_clause = dense_search(db, provider, query, 10, "LOCAL_DEMO", contract_filter)
        sparse_clause = sparse_search(db, query, 10, "LOCAL_DEMO", contract_filter)

        po_id = db.execute(text("""SELECT document_id FROM document_versions
          WHERE logical_id='PURCHASE_ORDER-PO0073' AND is_current""")).scalar_one()
        po_filter = {
            "document_id": po_id,
            "supplier_id": "S014",
            "document_type": "PURCHASE_ORDER",
        }
        line_query = "PO0073 PL0218 SKU023 60 each INR 2321.62"
        dense_line = dense_search(db, provider, line_query, 10, "LOCAL_DEMO", po_filter)
        sparse_line = sparse_search(db, line_query, 10, "LOCAL_DEMO", po_filter)

    expected_clause = "Notify Arbor within 24 hours of an expected delivery delay."
    for result in (dense_clause, sparse_clause):
        assert result["scores"]
        assert result["scores"][0]["chunk"]["document_logical_id"] == "CONTRACT-CT014"
        assert any(expected_clause in hit["chunk"]["text"] for hit in result["scores"])

    for result in (dense_line, sparse_line):
        assert result["scores"]
        assert all(
            not (
                hit["chunk"]["document_type"] in {"PURCHASE_ORDER", "INVOICE"}
                and hit["chunk"]["section_title"].startswith(
                    ("60 each x INR", "70 each x INR")
                )
            )
            for hit in result["scores"]
        )
        assert any(
            "Konkan Dining chair 23" in hit["chunk"]["text"]
            and "PL0218" in hit["chunk"]["text"]
            and "60 each x INR 2321.62 = 139297.20" in hit["chunk"]["text"]
            for hit in result["scores"]
        )


def test_hybrid_enforces_current_scope_and_preserves_source_provenance(engine):
    provider = BGEEmbeddingProvider(device="cpu")
    with engine.connect() as db:
        active = db.execute(text("""SELECT count(*) FROM chunk_embeddings e
          JOIN embedding_runs r ON r.embedding_config=e.embedding_config
            AND r.chunk_config=e.chunk_config AND r.is_current AND r.status='EMBEDDED'
          WHERE e.status='EMBEDDED' AND e.embedding_config=:config"""),
                              {"config": provider.metadata.embedding_config}).scalar_one()
        if active == 0:
            pytest.skip("Requires full corpus embeddings for the pinned BGE configuration")
        document_id = db.execute(text("""SELECT document_id FROM document_versions
          WHERE logical_id='CONTRACT-CT014' AND is_current""")).scalar_one()

    filters = {"document_id": document_id, "supplier_id": "S014", "document_type": "CONTRACT"}

    def run_dense(scope: str = "LOCAL_DEMO"):
        with engine.connect() as db:
            return dense_search(db, provider, "S014 expected delivery delay notice", 20, scope, filters)

    def run_sparse(scope: str = "LOCAL_DEMO"):
        with engine.connect() as db:
            return sparse_search(db, "S014 expected delivery delay notice", 20, scope, filters)

    result = hybrid_search(
        query="S014 expected delivery delay notice",
        dense_call=run_dense,
        bm25_call=run_sparse,
    )
    restricted = hybrid_search(
        query="S014 expected delivery delay notice",
        dense_call=lambda: run_dense("RESTRICTED"),
        bm25_call=lambda: run_sparse("RESTRICTED"),
    )

    assert result["degraded"] is False
    assert result["scores"]
    for hit in result["scores"]:
        child = hit["chunk"]
        assert child["document_id"] == document_id
        assert child["document_version"] == 1
        assert child["access_scope"] == "LOCAL_DEMO"
        assert hit["rrf_score"] == hit["score"]
        assert hit["dense_rank"] is not None or hit["bm25_rank"] is not None
        if child.get("parent_chunk_id"):
            assert hit["parent_context"]["chunk_id"] == child["parent_chunk_id"]
            assert hit["parent_context"]["document_id"] == child["document_id"]
            assert hit["parent_context"]["run_id"] == child["run_id"]
    assert restricted["scores"] == []
    assert restricted["degraded"] is False
