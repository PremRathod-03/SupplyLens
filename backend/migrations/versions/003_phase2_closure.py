"""Add durable risk and reliable outbox fields."""
from alembic import op
from sqlalchemy import Column, DateTime, Integer, String

revision = "003_phase2_closure"
down_revision = "002_phase2"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("risk_alerts", Column("first_shortage_date", DateTime(timezone=True)))
    op.add_column("risk_alerts", Column("effective_business_date", DateTime(timezone=True)))
    op.add_column("phase2_outbox", Column("lease_owner", String))
    op.add_column("phase2_outbox", Column("max_attempts", Integer, nullable=False, server_default="5"))
    op.add_column("phase2_outbox", Column("failed_at", DateTime(timezone=True)))

def downgrade():
    for table, column in (("phase2_outbox", "failed_at"), ("phase2_outbox", "max_attempts"), ("phase2_outbox", "lease_owner"), ("risk_alerts", "effective_business_date"), ("risk_alerts", "first_shortage_date")):
        op.drop_column(table, column)
