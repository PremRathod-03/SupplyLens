"""Preserve original document rows and add scoped immutable ingestion metadata."""
from alembic import op

revision = "004_document_ingestion"
down_revision = "003_phase2_closure"
branch_labels = None
depends_on = None

ENTITIES = {
    "supplier": ("suppliers", "supplier_id"), "product": ("products", "sku_id"),
    "contract": ("contracts", "contract_id"), "warehouse": ("warehouses", "warehouse_id"),
    "purchase_order": ("purchase_orders", "po_id"), "invoice": ("invoices", "invoice_id"),
    "shipment": ("shipments", "shipment_id"),
}


def upgrade():
    op.execute("""
    CREATE TABLE document_versions (
      document_id varchar PRIMARY KEY REFERENCES documents(document_id),
      logical_id varchar NOT NULL, access_scope varchar NOT NULL, source_classification varchar NOT NULL,
      version int NOT NULL CHECK (version>0), is_current boolean NOT NULL,
      supersedes varchar REFERENCES document_versions(document_id), title varchar NOT NULL,
      filename varchar NOT NULL, mime_type varchar NOT NULL, file_size bigint NOT NULL, page_count int NOT NULL,
      supplier_id varchar REFERENCES suppliers(supplier_id), dataset_version varchar, template_version varchar,
      source_digest varchar, generated_at timestamptz, effective_date date, expiry_date date,
      processing_status varchar NOT NULL CHECK (processing_status='READY_FOR_EXTRACTION'),
      UNIQUE(logical_id,access_scope,source_classification,version)
    );
    CREATE UNIQUE INDEX document_current ON document_versions(logical_id,access_scope,source_classification) WHERE is_current;
    CREATE INDEX document_library ON document_versions(access_scope,source_classification,supplier_id);
    CREATE TABLE document_ingestion_jobs (
      job_id varchar PRIMARY KEY, document_id varchar REFERENCES documents(document_id),
      source varchar NOT NULL, access_scope varchar NOT NULL, checksum varchar NOT NULL, status varchar NOT NULL,
      failure varchar, trace_id varchar NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz
    );
    """)
    for kind, (table, key) in ENTITIES.items():
        reference = f"FOREIGN KEY(entity_id) REFERENCES {table}({key})"
        if kind == "contract":
            reference = "FOREIGN KEY(entity_id,entity_version) REFERENCES contracts(contract_id,version)"
        op.execute(f"""CREATE TABLE document_link_{kind} (
          document_id varchar NOT NULL REFERENCES document_versions(document_id),
          entity_id varchar NOT NULL, entity_version int, PRIMARY KEY(document_id,entity_id),
          {reference});
          CREATE INDEX document_link_{kind}_lookup ON document_link_{kind}(entity_id)""")


def downgrade():
    for kind in ENTITIES:
        op.drop_table(f"document_link_{kind}")
    op.drop_table("document_ingestion_jobs")
    op.drop_table("document_versions")
