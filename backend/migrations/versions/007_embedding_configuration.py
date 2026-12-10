"""Version embedding semantics independently from the document chunking config."""

from alembic import op

revision = "007_embedding_configuration"
down_revision = "006_retrieval_artifacts"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    ALTER TABLE embedding_runs
      ADD COLUMN embedding_config varchar NOT NULL DEFAULT 'legacy-mean-l2-query-v1',
      ADD COLUMN pooling_strategy varchar NOT NULL DEFAULT 'mean',
      ADD COLUMN query_instruction varchar NOT NULL DEFAULT 'Represent this sentence for searching relevant passages: ',
      ADD COLUMN input_token_limit int NOT NULL DEFAULT 512,
      ADD COLUMN configuration_digest varchar NOT NULL DEFAULT 'legacy-phase-4c-mean-pooling';
    ALTER TABLE chunk_embeddings
      ADD COLUMN embedding_config varchar NOT NULL DEFAULT 'legacy-mean-l2-query-v1',
      ADD COLUMN pooling_strategy varchar NOT NULL DEFAULT 'mean',
      ADD COLUMN query_instruction varchar NOT NULL DEFAULT 'Represent this sentence for searching relevant passages: ',
      ADD COLUMN input_token_limit int NOT NULL DEFAULT 512,
      ADD COLUMN configuration_digest varchar NOT NULL DEFAULT 'legacy-phase-4c-mean-pooling';
    UPDATE chunk_embeddings e SET
      embedding_config=r.embedding_config,
      pooling_strategy=r.pooling_strategy,
      query_instruction=r.query_instruction,
      input_token_limit=r.input_token_limit,
      configuration_digest=r.configuration_digest
    FROM embedding_runs r WHERE r.run_id=e.run_id;
    ALTER TABLE chunk_embeddings DROP CONSTRAINT chunk_embeddings_chunk_id_chunk_config_model_name_model_rev_key;
    ALTER TABLE chunk_embeddings ADD CONSTRAINT chunk_embeddings_config_unique
      UNIQUE(chunk_id,chunk_config,embedding_config);
    DROP INDEX embedding_runs_current;
    CREATE UNIQUE INDEX embedding_runs_current
      ON embedding_runs(chunk_config) WHERE is_current;
    CREATE INDEX chunk_embeddings_config_lookup
      ON chunk_embeddings(embedding_config,chunk_config,status,access_scope);
    """)


def downgrade():
    op.execute("""
    DROP INDEX chunk_embeddings_config_lookup;
    DROP INDEX embedding_runs_current;
    CREATE UNIQUE INDEX embedding_runs_current
      ON embedding_runs(chunk_config,model_name,model_revision) WHERE is_current;
    ALTER TABLE chunk_embeddings DROP CONSTRAINT chunk_embeddings_config_unique;
    ALTER TABLE chunk_embeddings ADD CONSTRAINT chunk_embeddings_chunk_id_chunk_config_model_name_model_rev_key
      UNIQUE(chunk_id,chunk_config,model_name,model_revision);
    ALTER TABLE chunk_embeddings DROP COLUMN configuration_digest;
    ALTER TABLE chunk_embeddings DROP COLUMN input_token_limit;
    ALTER TABLE chunk_embeddings DROP COLUMN query_instruction;
    ALTER TABLE chunk_embeddings DROP COLUMN pooling_strategy;
    ALTER TABLE chunk_embeddings DROP COLUMN embedding_config;
    ALTER TABLE embedding_runs DROP COLUMN configuration_digest;
    ALTER TABLE embedding_runs DROP COLUMN input_token_limit;
    ALTER TABLE embedding_runs DROP COLUMN query_instruction;
    ALTER TABLE embedding_runs DROP COLUMN pooling_strategy;
    ALTER TABLE embedding_runs DROP COLUMN embedding_config;
    """)
