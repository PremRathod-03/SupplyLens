"""Local operator commands for the generated baseline corpus."""
import argparse
import hashlib
import json
from collections import Counter
from uuid import UUID

from sqlalchemy import create_engine, text

from app.config import Settings
from app.documents.corpus import ROOT
from app.documents.schemas import DocumentInput, document_id
from app.documents.service import ingest
from app.providers.storage import LocalStorage


def run(action: str, profile: str) -> dict:
    settings = Settings()
    if settings.app_env not in {"development", "test"} or settings.postgres_host not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("A local development database is required")
    manifest_name = "documents-dev.json" if profile == "dev" else "documents-1.0.json"
    manifest = json.loads((ROOT / "data/manifests" / manifest_name).read_bytes())
    engine = create_engine(settings.database_url)
    storage = LocalStorage()
    counts: Counter[str] = Counter()
    try:
        with engine.connect() as db:
            if action == "summary":
                return dict(db.execute(text("SELECT status,count(*) FROM document_ingestion_jobs GROUP BY status")).all())
            baseline = db.execute(text("SELECT checksum FROM dataset_manifests WHERE dataset_version=:version"),
                                  {"version": manifest["dataset_version"]}).scalar_one()
            if baseline != manifest["dataset_checksum"] or manifest["profile"] != profile:
                raise ValueError("Manifest does not match installed dataset or profile")
            for row in manifest["documents"]:
                meta = DocumentInput.model_validate({k: v for k, v in row.items() if k in DocumentInput.model_fields})
                identifier = str(UUID(row["document_id"]))
                if identifier != document_id(meta) or meta.access_scope != "LOCAL_DEMO" or meta.source_classification != "SYNTHETIC_BASELINE":
                    raise ValueError("Unexpected manifest identity or provenance")
                blob = (ROOT / "data/storage/generated" / profile / (identifier + ".pdf")).read_bytes()
                checksum = hashlib.sha256(blob).hexdigest()
                if checksum != row["sha256"] or len(blob) != row["size_bytes"]:
                    raise ValueError(f"Generated file differs from manifest for {identifier}")
                if action == "ingest":
                    result = ingest(engine, storage, meta, blob)
                    if result["document_id"] != identifier:
                        raise RuntimeError(f"Ingestion failed for {identifier}")
                    counts["duplicate" if result["duplicate"] else "stored"] += 1
                else:
                    stored = db.execute(text("""SELECT checksum,storage_uri,file_size,page_count FROM documents
                        JOIN document_versions USING(document_id) WHERE document_id=:id"""), {"id": identifier}).one()
                    if stored.checksum != checksum or stored.file_size != len(blob) or stored.page_count != row["page_count"]:
                        raise ValueError(f"Invalid stored metadata for {identifier}")
                    if storage.get(stored.storage_uri) != blob:
                        raise ValueError(f"Stored file mismatch for {identifier}")
                    for entity in meta.entities:
                        query = text(f"SELECT 1 FROM document_link_{entity.entity_type} WHERE document_id=:id AND entity_id=:entity")
                        if db.scalar(query, {"id":identifier, "entity":entity.entity_id}) != 1:
                            raise ValueError(f"Missing canonical entity link for {identifier}")
                    counts["verified"] += 1
        return dict(counts)
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["ingest", "validate", "summary"])
    parser.add_argument("--profile", choices=["dev", "full"], default="dev")
    args = parser.parse_args()
    print(json.dumps(run(args.action, args.profile)))
