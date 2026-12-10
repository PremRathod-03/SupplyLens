from alembic import op

revision = "005_extraction_chunks"
down_revision = "004_document_ingestion"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE document_processing_runs (
      run_id varchar PRIMARY KEY, document_id varchar NOT NULL REFERENCES document_versions(document_id),
      checksum varchar NOT NULL, extractor_version varchar NOT NULL, normalization_version varchar NOT NULL,
      chunking_config_version varchar NOT NULL, status varchar NOT NULL, attempt int NOT NULL DEFAULT 1,
      current_step varchar NOT NULL, extraction_coverage numeric, parent_count int NOT NULL DEFAULT 0,
      child_count int NOT NULL DEFAULT 0, warnings jsonb NOT NULL DEFAULT '[]', error varchar,
      started_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz, duration_ms int,
      is_current boolean NOT NULL DEFAULT false
    );
    CREATE UNIQUE INDEX processing_current ON document_processing_runs(document_id) WHERE is_current;
    CREATE TABLE extraction_pages (
      run_id varchar NOT NULL REFERENCES document_processing_runs(run_id), page_number int NOT NULL,
      width numeric NOT NULL, height numeric NOT NULL, raw_text text NOT NULL, normalized_text text NOT NULL,
      status varchar NOT NULL, warnings jsonb NOT NULL DEFAULT '[]', PRIMARY KEY(run_id,page_number)
    );
    CREATE TABLE extraction_blocks (
      run_id varchar NOT NULL, page_number int NOT NULL, block_index int NOT NULL, reading_order int NOT NULL,
      text text NOT NULL, x0 numeric NOT NULL, y0 numeric NOT NULL, x1 numeric NOT NULL, y1 numeric NOT NULL,
      font_size numeric, PRIMARY KEY(run_id,page_number,block_index),
      FOREIGN KEY(run_id,page_number) REFERENCES extraction_pages(run_id,page_number)
    );
    CREATE TABLE extracted_tables (
      run_id varchar NOT NULL REFERENCES document_processing_runs(run_id), table_id varchar NOT NULL,
      page_number int NOT NULL, bbox jsonb NOT NULL, headers jsonb NOT NULL, rows jsonb NOT NULL,
      PRIMARY KEY(run_id,table_id)
    );
    CREATE TABLE document_chunks (
      chunk_id varchar PRIMARY KEY, run_id varchar NOT NULL REFERENCES document_processing_runs(run_id),
      document_id varchar NOT NULL REFERENCES document_versions(document_id), chunk_type varchar NOT NULL CHECK(chunk_type IN ('PARENT','CHILD')),
      parent_chunk_id varchar REFERENCES document_chunks(chunk_id), sequence int NOT NULL, section_title varchar,
      clause_id varchar, text text NOT NULL, token_count int NOT NULL, tokenizer varchar NOT NULL,
      token_accuracy varchar NOT NULL, page_start int NOT NULL, page_end int NOT NULL, raw_refs jsonb NOT NULL,
      table_ref varchar, content_checksum varchar NOT NULL, access_scope varchar NOT NULL,
      source_classification varchar NOT NULL, processing_status varchar NOT NULL,
      UNIQUE(run_id,chunk_id)
    );
    CREATE INDEX document_chunks_lookup ON document_chunks(document_id,chunk_type,sequence);
    """)


def downgrade():
    op.drop_table("document_chunks")
    op.drop_table("extracted_tables")
    op.drop_table("extraction_blocks")
    op.drop_table("extraction_pages")
    op.drop_index("processing_current")
    op.drop_table("document_processing_runs")
