"""Add operational-state, risk, simulation, event, and outbox tables."""

from alembic import op
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)

revision = "002_phase2"
down_revision = "001_enterprise"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "operational_state",
        Column("state_id", String, primary_key=True),
        Column("version", Integer, nullable=False, unique=True),
        Column("baseline_checksum", String, nullable=False),
        Column("effective_at", DateTime(timezone=True), nullable=False),
        Column("status", String, nullable=False),
        CheckConstraint("status IN ('CURRENT','SUPERSEDED')"),
    )
    op.create_table(
        "risk_alerts",
        Column("risk_id", String, primary_key=True),
        Column("supplier_id", String, ForeignKey("suppliers.supplier_id")),
        Column("sku_id", String, ForeignKey("products.sku_id"), nullable=False),
        Column(
            "warehouse_id",
            String,
            ForeignKey("warehouses.warehouse_id"),
            nullable=False,
        ),
        Column("score", Integer, nullable=False),
        Column("severity", String, nullable=False),
        Column("conditions", JSON, nullable=False),
        Column("operational_version", Integer, nullable=False),
        Column("status", String, nullable=False),
        Column("first_detected_at", DateTime(timezone=True), nullable=False),
        Column("last_evaluated_at", DateTime(timezone=True), nullable=False),
        CheckConstraint("score>=0 AND score<=100"),
        CheckConstraint("severity IN ('LOW','MEDIUM','HIGH','CRITICAL')"),
        CheckConstraint("status IN ('ACTIVE','RESOLVED','SUPERSEDED')"),
        UniqueConstraint(
            "supplier_id", "sku_id", "warehouse_id", "operational_version"
        ),
    )
    op.create_table(
        "simulation_runs",
        Column("simulation_id", String, primary_key=True),
        Column("baseline_version", Integer, nullable=False),
        Column("scenario_type", String, nullable=False),
        Column("parameters", JSON, nullable=False),
        Column("result", JSON, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "phase2_events",
        Column("event_id", String, primary_key=True),
        Column("event_type", String, nullable=False),
        Column("schema_version", Integer, nullable=False),
        Column("source", String, nullable=False),
        Column("target_entity", String, nullable=False),
        Column("payload", JSON, nullable=False),
        Column("occurred_at", DateTime(timezone=True), nullable=False),
        Column("ingested_at", DateTime(timezone=True), nullable=False),
        Column("status", String, nullable=False),
        Column("operational_version", Integer, nullable=False),
        CheckConstraint(
            "event_type IN ('SHIPMENT_DELAYED','SUPPLIER_OUTAGE','SUPPLIER_RECOVERED','DEMAND_SPIKE','PARTIAL_RECEIPT','GOODS_RECEIVED')"
        ),
        CheckConstraint("status IN ('APPLIED','REJECTED')"),
    )
    op.create_table(
        "phase2_outbox",
        Column("job_id", String, primary_key=True),
        Column(
            "event_id", String, ForeignKey("phase2_events.event_id"), nullable=False
        ),
        Column("status", String, nullable=False),
        Column("attempts", Integer, nullable=False),
        Column("available_at", DateTime(timezone=True), nullable=False),
        Column("leased_until", DateTime(timezone=True)),
        Column("last_error", String),
        CheckConstraint("status IN ('PENDING','PROCESSING','COMPLETED','FAILED')"),
    )


def downgrade():
    for table in (
        "phase2_outbox",
        "phase2_events",
        "simulation_runs",
        "risk_alerts",
        "operational_state",
    ):
        op.drop_table(table)
