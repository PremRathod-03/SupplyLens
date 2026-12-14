"""Scope durable graph projection jobs to one managed Neo4j projection."""

from alembic import op

revision = "010_graph_projection_scope"
down_revision = "009_knowledge_graph"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE graph_projection_outbox ADD COLUMN projection text NOT NULL DEFAULT 'supplylens-main'")
    op.execute("ALTER TABLE graph_projection_outbox DROP CONSTRAINT graph_projection_outbox_event_id_key")
    op.execute("ALTER TABLE graph_projection_outbox ADD CONSTRAINT graph_projection_outbox_projection_event_key UNIQUE(projection,event_id)")
    op.execute("DROP INDEX graph_projection_outbox_ready")
    op.execute("CREATE INDEX graph_projection_outbox_ready ON graph_projection_outbox(projection,status,available_at)")


def downgrade() -> None:
    op.execute("DROP INDEX graph_projection_outbox_ready")
    op.execute("CREATE INDEX graph_projection_outbox_ready ON graph_projection_outbox(status,available_at)")
    op.execute("ALTER TABLE graph_projection_outbox DROP CONSTRAINT graph_projection_outbox_projection_event_key")
    op.execute("ALTER TABLE graph_projection_outbox ADD CONSTRAINT graph_projection_outbox_event_id_key UNIQUE(event_id)")
    op.execute("ALTER TABLE graph_projection_outbox DROP COLUMN projection")
