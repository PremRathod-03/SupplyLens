import pytest
from sqlalchemy import create_engine, text

from app.config import Settings
from app.documents.processing import process_document
from app.providers.storage import LocalStorage

pytestmark = pytest.mark.document_integration


@pytest.fixture(scope="module")
def engine():
    return create_engine(Settings().database_url)

@pytest.fixture(autouse=True)
def processed_corpus(engine):
    with engine.connect() as db:
        count = db.execute(text("SELECT count(*) FROM document_processing_runs WHERE is_current")).scalar_one()
    if count == 0:
        pytest.skip("Requires the processed Phase 4B corpus")


def test_active_processing_runs_have_parent_child_integrity(engine):
    with engine.connect() as db:
        assert db.execute(text("SELECT count(*) FROM document_processing_runs WHERE is_current")).scalar_one() == 1030
        assert db.execute(text("""SELECT count(*) FROM document_chunks c
            JOIN document_processing_runs r USING(run_id)
            WHERE r.is_current AND c.chunk_type='CHILD' AND c.parent_chunk_id IS NULL""")).scalar_one() == 0


def test_signature_contract_text_and_provenance(engine):
    with engine.connect() as db:
        row = db.execute(text("""SELECT p.normalized_text,p.page_number,c.chunk_id,c.document_id
            FROM document_versions v JOIN documents d ON d.document_id=v.document_id
            JOIN document_link_supplier l ON l.document_id=v.document_id
            JOIN document_processing_runs r ON r.document_id=v.document_id AND r.is_current
            JOIN extraction_pages p USING(run_id)
            JOIN document_chunks c USING(run_id)
            WHERE l.entity_id='S014' AND d.document_type='CONTRACT'
            AND lower(p.normalized_text) LIKE '%delay notification%' AND c.chunk_type='CHILD'
            LIMIT 1""")).mappings().one()
        assert "delay notification" in row["normalized_text"].lower()
        assert row["page_number"] >= 1
        assert row["chunk_id"] and row["document_id"]


def test_reprocessing_same_configuration_is_idempotent(engine):
    with engine.connect() as db:
        document_id = db.execute(text("""SELECT v.document_id FROM document_versions v
            JOIN documents d ON d.document_id=v.document_id
            WHERE supplier_id='S014' AND d.document_type='CONTRACT' LIMIT 1""")).scalar_one()
        before = db.execute(text("SELECT count(*) FROM document_processing_runs WHERE document_id=:id"),
                             {"id": document_id}).scalar_one()
    result = process_document(engine, LocalStorage(), document_id)
    with engine.connect() as db:
        after = db.execute(text("SELECT count(*) FROM document_processing_runs WHERE document_id=:id"),
                            {"id": document_id}).scalar_one()
    assert result["duplicate"] is True
    assert after == before
