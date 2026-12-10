import hashlib
import io
import re
from uuid import uuid4

from pypdf import PdfReader
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.documents.schemas import DocumentInput, document_id
from app.providers.storage import Storage

MAX_BYTES = 10 * 1024 * 1024
ENTITY_TYPES = ("supplier", "product", "contract", "warehouse", "purchase_order", "invoice", "shipment")


class Rejection(ValueError):
    def __init__(self, message: str, code: int = 422):
        super().__init__(message)
        self.code = code
        self.job_id: str | None = None


def validate_pdf(data: bytes, filename: str, mime_type: str) -> int:
    if len(data) > MAX_BYTES:
        raise Rejection("File exceeds 10 MiB", 413)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9()_. -]{0,175}\.pdf", filename, re.I):
        raise Rejection("A safe PDF filename is required")
    if mime_type != "application/pdf" or not data.startswith(b"%PDF-"):
        raise Rejection("Upload must be a PDF", 415)
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise Rejection("Encrypted PDF is unsupported")
        pages = len(reader.pages)
        if not 1 <= pages <= 50:
            raise Rejection("PDF must contain 1 to 50 pages")
        for page in reader.pages:
            if page.get("/Type") != "/Page":
                raise Rejection("Malformed PDF page")
    except Rejection:
        raise
    except Exception:
        raise Rejection("Malformed PDF") from None
    return pages


def ingest(engine: Engine, storage: Storage, meta: DocumentInput, data: bytes,
           trace_id: str = "cli", mime_type: str = "application/pdf") -> dict:
    job = uuid4().hex
    checksum = hashlib.sha256(data).hexdigest()
    identity = document_id(meta)
    values = {**meta.model_dump(exclude={"entities"}), "job": job, "id": identity,
              "checksum": checksum, "trace": trace_id, "size": len(data)}
    with engine.begin() as db:
        db.execute(text("""INSERT INTO document_ingestion_jobs(job_id,source,access_scope,checksum,trace_id,status)
            VALUES(:job,:source_classification,:access_scope,:checksum,:trace,'RECEIVED')"""), values)
    try:
        with engine.begin() as db:
            db.execute(text("UPDATE document_ingestion_jobs SET status='VALIDATING' WHERE job_id=:job"), values)
        values["pages"] = validate_pdf(data, meta.filename, mime_type)
        scopes = {"USER_UPLOADED": "ADMIN", "SYNTHETIC_EVALUATION": "EVALUATION", "SYNTHETIC_BASELINE": "LOCAL_DEMO"}
        if scopes[meta.source_classification] != meta.access_scope:
            raise Rejection("Invalid provenance and access scope")
        with engine.begin() as db:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:identity, 0))"),
                       {"identity": f"{meta.source_classification}/{meta.access_scope}/{meta.logical_id}"})
            previous = db.execute(text("""SELECT d.checksum,v.version,v.document_id FROM document_versions v
                JOIN documents d USING(document_id) WHERE logical_id=:logical_id AND v.access_scope=:access_scope
                AND source_classification=:source_classification AND is_current"""), values).mappings().first()
            existing = db.scalar(text("SELECT checksum FROM documents WHERE document_id=:id"), values)
            if existing and existing != checksum:
                raise Rejection("Version conflicts with stored content", 409)
            if not existing and meta.version != (previous["version"] + 1 if previous else 1):
                raise Rejection("Expected next consecutive version", 409)
            if storage.put(data) != checksum:
                raise OSError("Storage verification failed")
            if not existing:
                values["previous"] = previous["document_id"] if previous else None
                db.execute(text("""INSERT INTO documents(document_id,document_type,related_entity_id,storage_uri,
                  checksum,version,access_scope,source_type,created_at) VALUES(:id,:document_type,:logical_id,
                  :checksum,:checksum,:version,:access_scope,:source_classification,now())"""), values)
                if previous:
                    db.execute(text("UPDATE document_versions SET is_current=false WHERE document_id=:previous"), values)
                db.execute(text("""INSERT INTO document_versions(document_id,logical_id,access_scope,source_classification,
                  version,is_current,supersedes,title,filename,mime_type,file_size,page_count,supplier_id,dataset_version,
                  template_version,source_digest,generated_at,effective_date,expiry_date,processing_status)
                  VALUES(:id,:logical_id,:access_scope,:source_classification,:version,true,:previous,:title,:filename,
                  'application/pdf',:size,:pages,:supplier_id,:dataset_version,:template_version,:source_digest,
                  :generated_at,:effective_date,:expiry_date,'READY_FOR_EXTRACTION')"""), values)
                links = {(e.entity_type, e.entity_id) for e in meta.entities}
                if meta.supplier_id:
                    links.add(("supplier", meta.supplier_id))
                for kind, key in sorted(links):
                    if kind not in ENTITY_TYPES:
                        raise Rejection("Unsupported entity type")
                    if kind == "contract":
                        version = db.scalar(text("SELECT version FROM contracts WHERE contract_id=:key ORDER BY version DESC LIMIT 1"), {"key": key})
                        db.execute(text(f"INSERT INTO document_link_{kind}(document_id,entity_id,entity_version) VALUES(:id,:key,:version)"),
                                   {"id": identity, "key": key, "version": version})
                    else:
                        db.execute(text(f"INSERT INTO document_link_{kind}(document_id,entity_id) VALUES(:id,:key)"), {"id": identity, "key": key})
            db.execute(text("""UPDATE document_ingestion_jobs SET document_id=:id,status='READY_FOR_EXTRACTION',
                completed_at=now() WHERE job_id=:job"""), values)
        return {"job_id": job, "document_id": identity, "status": "READY_FOR_EXTRACTION", "duplicate": bool(existing)}
    except Exception as exc:
        error = exc if isinstance(exc, Rejection) else (
            Rejection("Invalid entity reference") if isinstance(exc, IntegrityError)
            and getattr(exc.orig, "sqlstate", "") == "23503" else Rejection("Ingestion failed", 503))
        error.job_id = job
        with engine.begin() as db:
            db.execute(text("""UPDATE document_ingestion_jobs SET status=:status, failure=:failure,
                completed_at=now() WHERE job_id=:job"""),
                       {"status": "FAILED" if error.code >= 500 else "REJECTED", "failure": str(error), "job": job})
        raise error from None
