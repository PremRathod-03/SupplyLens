"""Phase 4C dense embeddings and sparse-index metadata."""
from alembic import op

revision = "006_retrieval_artifacts"
down_revision = "005_extraction_chunks"
branch_labels = None
depends_on = None

def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""
    CREATE TABLE embedding_runs (
      run_id varchar PRIMARY KEY, chunk_config varchar NOT NULL, model_name varchar NOT NULL,
      model_revision varchar NOT NULL, tokenizer_revision varchar NOT NULL, dimensions int NOT NULL,
      normalization varchar NOT NULL, device varchar NOT NULL, status varchar NOT NULL,
      attempted int NOT NULL DEFAULT 0, embedded int NOT NULL DEFAULT 0, skipped int NOT NULL DEFAULT 0,
      failed int NOT NULL DEFAULT 0, error varchar, started_at timestamptz NOT NULL DEFAULT now(),
      completed_at timestamptz, is_current boolean NOT NULL DEFAULT false
    );
    CREATE UNIQUE INDEX embedding_runs_current ON embedding_runs(chunk_config,model_name,model_revision) WHERE is_current;
    CREATE TABLE chunk_embeddings (
      embedding_id varchar PRIMARY KEY, chunk_id varchar NOT NULL REFERENCES document_chunks(chunk_id),
      document_id varchar NOT NULL, run_id varchar NOT NULL REFERENCES embedding_runs(run_id),
      chunk_config varchar NOT NULL, model_name varchar NOT NULL, model_revision varchar NOT NULL,
      tokenizer_revision varchar NOT NULL, dimensions int NOT NULL, normalization varchar NOT NULL,
      input_digest varchar NOT NULL, vector vector(384) NOT NULL, access_scope varchar NOT NULL,
      source_classification varchar NOT NULL, status varchar NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(chunk_id,chunk_config,model_name,model_revision)
    );
    CREATE INDEX chunk_embeddings_lookup ON chunk_embeddings(document_id,status,access_scope);
    CREATE TABLE sparse_index_runs (
      index_id varchar PRIMARY KEY, chunk_config varchar NOT NULL, tokenizer_version varchar NOT NULL,
      k1 numeric NOT NULL, b numeric NOT NULL, document_count int NOT NULL, average_document_length numeric NOT NULL,
      vocabulary_size int NOT NULL, corpus_checksum varchar NOT NULL, status varchar NOT NULL,
      index_path varchar, created_at timestamptz NOT NULL DEFAULT now(), is_current boolean NOT NULL DEFAULT false
    );
    CREATE UNIQUE INDEX sparse_index_current ON sparse_index_runs(chunk_config,tokenizer_version) WHERE is_current;
    """)

def downgrade():
    op.drop_index("sparse_index_current")
    op.drop_table("sparse_index_runs")
    op.drop_index("chunk_embeddings_lookup")
    op.drop_table("chunk_embeddings")
    op.drop_index("embedding_runs_current")
    op.drop_table("embedding_runs")
