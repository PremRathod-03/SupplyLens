"""Durable synchronization state for the derived Neo4j projection."""

from alembic import op

revision = "009_knowledge_graph"
down_revision = "008_structured_analytics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE graph_projection_outbox (
            job_id text PRIMARY KEY,
            event_id text UNIQUE REFERENCES phase2_events(event_id),
            requested_dataset_version text NOT NULL,
            requested_operational_version integer NOT NULL,
            status text NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING','PROCESSING','COMPLETED','FAILED')),
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            max_attempts integer NOT NULL DEFAULT 5 CHECK (max_attempts BETWEEN 1 AND 10),
            available_at timestamptz NOT NULL DEFAULT now(),
            lease_owner text,
            leased_until timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            completed_at timestamptz,
            failed_at timestamptz,
            last_error text
        )
    """)
    op.execute("CREATE INDEX graph_projection_outbox_ready ON graph_projection_outbox(status,available_at)")
    op.execute("""
        CREATE TABLE graph_projection_state (
            projection text PRIMARY KEY,
            dataset_version text,
            operational_version integer NOT NULL DEFAULT -1,
            projection_version integer NOT NULL DEFAULT 0,
            status text NOT NULL DEFAULT 'STALE'
                CHECK (status IN ('CURRENT','STALE','FAILED')),
            node_count integer NOT NULL DEFAULT 0 CHECK (node_count >= 0),
            relationship_count integer NOT NULL DEFAULT 0 CHECK (relationship_count >= 0),
            synchronized_at timestamptz,
            last_error text
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS graph_projection_state")
    op.execute("DROP TABLE IF EXISTS graph_projection_outbox")
