from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ValidationError
from sqlalchemy import Connection, text
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api.intelligence import require_admin
from app.documents.processing import process_document
from app.documents.schemas import DocumentInput
from app.documents.service import ENTITY_TYPES, MAX_BYTES, Rejection, ingest
from app.providers.storage import LocalStorage

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
PUBLIC = "v.source_classification='SYNTHETIC_BASELINE' AND v.access_scope='LOCAL_DEMO'"
SELECT = """SELECT v.*, d.document_type,d.checksum,d.created_at AS uploaded_at,
            COALESCE((SELECT status FROM document_processing_runs p WHERE p.document_id=v.document_id AND p.is_current), v.processing_status) AS processing_status,
            (SELECT extraction_coverage FROM document_processing_runs p WHERE p.document_id=v.document_id AND p.is_current) AS extraction_coverage,
            (SELECT parent_count FROM document_processing_runs p WHERE p.document_id=v.document_id AND p.is_current) AS parent_count,
            (SELECT child_count FROM document_processing_runs p WHERE p.document_id=v.document_id AND p.is_current) AS child_count,
            (SELECT warnings FROM document_processing_runs p WHERE p.document_id=v.document_id AND p.is_current) AS processing_warnings,
            (SELECT completed_at FROM document_processing_runs p WHERE p.document_id=v.document_id AND p.is_current) AS processed_at
            FROM document_versions v JOIN documents d USING(document_id)"""
ENTITY_ROWS = " UNION ALL ".join(
    f"SELECT '{kind}' AS entity_type,entity_id,document_id FROM document_link_{kind}" for kind in ENTITY_TYPES)


class Record(DocumentInput):
    document_id: str
    page_count: int
    file_size: int
    checksum: str
    processing_status: str
    mime_type: str
    is_current: bool
    supersedes: str | None
    uploaded_at: datetime
    extraction_coverage: float | None = None
    parent_count: int | None = None
    child_count: int | None = None
    processing_warnings: list | None = None
    processed_at: datetime | None = None


class Page(BaseModel):
    items: list[Record]
    total: int


class UploadResult(BaseModel):
    job_id: str
    document_id: str
    status: str
    duplicate: bool


class Job(BaseModel):
    job_id: str
    document_id: str | None
    source: str
    access_scope: str
    checksum: str
    status: str
    failure: str | None
    trace_id: str
    created_at: datetime
    completed_at: datetime | None


def access(request: Request, token: str | None) -> str:
    if token is None:
        return PUBLIC
    admin(request, token)
    return "true"


def admin(request: Request, token: str | None):
    require_admin(request, token)
    if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
        raise HTTPException(403, "Loopback administrative access required")


def fetch_record(db: Connection, identity: str, scope: str) -> dict:
    row = db.execute(text(f"{SELECT} WHERE v.document_id=:id AND {scope}"), {"id": identity}).mappings().first()
    if not row:
        raise HTTPException(404, "Document unavailable")
    entities = db.execute(text(f"SELECT entity_type,entity_id FROM ({ENTITY_ROWS}) e WHERE document_id=:id ORDER BY 1,2"),
                          {"id": identity}).mappings().all()
    return {**row, "entities": [dict(e) for e in entities]}


@router.get("", response_model=Page)
def listing(request: Request, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
            document_type: str = "", supplier_id: str = "", related_entity: str = "", status: str = "",
            version: int | None = Query(None, ge=1), source_classification: str = "", q: str = Query("", max_length=200),
            sort: Literal["title", "-title", "version", "-version", "document_type"] = "title",
            x_admin_token: str | None = Header(None)):
    conditions = [access(request, x_admin_token)]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    for column, value in [("d.document_type", document_type), ("v.supplier_id", supplier_id),
                          ("v.processing_status", status), ("v.version", version),
                          ("v.source_classification", source_classification)]:
        if value:
            key = column.split(".")[1]
            conditions.append(f"{column}=:{key}")
            params[key] = value
    if not version:
        conditions.append("v.is_current")
    if q:
        conditions.append("concat_ws(' ',v.title,v.filename,v.logical_id,v.supplier_id) ILIKE :q")
        params["q"] = f"%{q}%"
    if related_entity:
        conditions.append(f"EXISTS (SELECT 1 FROM ({ENTITY_ROWS}) e WHERE e.document_id=v.document_id AND e.entity_id=:entity)")
        params["entity"] = related_entity
    where = " AND ".join(conditions)
    order = {"title":"v.title","-title":"v.title DESC","version":"v.version","-version":"v.version DESC",
             "document_type":"d.document_type"}[sort]
    with request.app.state.db.sql.connect() as db:
        total = db.scalar(text(f"SELECT count(*) FROM ({SELECT} WHERE {where}) results"), params)
        rows = db.execute(text(f"{SELECT} WHERE {where} ORDER BY {order},v.document_id LIMIT :limit OFFSET :offset"),
                          params).mappings().all()
    return {"items": list(rows), "total": total}


@router.get("/jobs/{job_id}", response_model=Job)
def job_status(job_id: str, request: Request, x_admin_token: str | None = Header(None)):
    admin(request, x_admin_token)
    with request.app.state.db.sql.connect() as db:
        result = db.execute(text("SELECT * FROM document_ingestion_jobs WHERE job_id=:id"), {"id": job_id}).mappings().first()
    if not result:
        raise HTTPException(404, "Job unavailable")
    return result


@router.get("/{document_id}", response_model=Record)
def detail(document_id: str, request: Request, x_admin_token: str | None = Header(None)):
    scope = access(request, x_admin_token)
    with request.app.state.db.sql.connect() as db:
        return fetch_record(db, document_id, scope)


@router.get("/{document_id}/versions", response_model=Page)
def versions(document_id: str, request: Request, x_admin_token: str | None = Header(None)):
    scope = access(request, x_admin_token)
    with request.app.state.db.sql.connect() as db:
        current = fetch_record(db, document_id, scope)
        rows = db.execute(text(f"""{SELECT} WHERE v.logical_id=:logical_id AND v.access_scope=:access_scope
            AND v.source_classification=:source_classification ORDER BY v.version DESC"""), current).mappings().all()
    return {"items": list(rows), "total": len(rows)}


@router.get("/{document_id}/processing")
def processing_status(document_id: str, request: Request, x_admin_token: str | None = Header(None)):
    scope = access(request, x_admin_token)
    with request.app.state.db.sql.connect() as db:
        record = fetch_record(db, document_id, scope)
        runs = db.execute(text("""SELECT run_id,status,current_step,attempt,extractor_version,
            normalization_version,chunking_config_version,extraction_coverage,parent_count,child_count,
            warnings,error,started_at,completed_at,duration_ms,is_current
            FROM document_processing_runs WHERE document_id=:id ORDER BY started_at DESC"""),
                          {"id": document_id}).mappings().all()
    return {"document_id": record["document_id"], "items": list(runs)}


@router.get("/{document_id}/extraction")
def extraction(document_id: str, request: Request, page: int | None = Query(None, ge=1),
               x_admin_token: str | None = Header(None)):
    scope = access(request, x_admin_token)
    with request.app.state.db.sql.connect() as db:
        record = fetch_record(db, document_id, scope)
        run = db.execute(text("SELECT run_id FROM document_processing_runs WHERE document_id=:id AND is_current"),
                         {"id": document_id}).scalar_one_or_none()
        if not run:
            return {"document_id": document_id, "pages": [], "tables": []}
        params = {"run": run}
        page_clause = ""
        if page:
            page_clause = " AND page_number=:page"
            params["page"] = page
        pages = db.execute(text("SELECT * FROM extraction_pages WHERE run_id=:run" + page_clause + " ORDER BY page_number"), params).mappings().all()
        tables = db.execute(text("SELECT * FROM extracted_tables WHERE run_id=:run" + page_clause + " ORDER BY page_number,table_id"), params).mappings().all()
    return {"document_id": record["document_id"], "pages": list(pages), "tables": list(tables)}


@router.get("/{document_id}/chunks")
def chunks(document_id: str, request: Request, chunk_type: str = Query("", pattern="^(|PARENT|CHILD)$"),
           page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100),
           x_admin_token: str | None = Header(None)):
    scope = access(request, x_admin_token)
    with request.app.state.db.sql.connect() as db:
        record = fetch_record(db, document_id, scope)
        params = {"id": document_id, "limit": page_size, "offset": (page - 1) * page_size}
        condition = "document_id=:id"
        if chunk_type:
            condition += " AND chunk_type=:type"
            params["type"] = chunk_type
        total = db.scalar(text("SELECT count(*) FROM document_chunks WHERE " + condition), params)
        values = db.execute(text("SELECT * FROM document_chunks WHERE " + condition +
                                 " ORDER BY sequence LIMIT :limit OFFSET :offset"), params).mappings().all()
    return {"document_id": record["document_id"], "items": list(values), "total": total, "page": page, "page_size": page_size}


@router.post("/{document_id}/process")
def process(document_id: str, request: Request, x_admin_token: str | None = Header(None)):
    admin(request, x_admin_token)
    try:
        return process_document(request.app.state.db.sql, LocalStorage(), document_id, trace_id=request.state.trace_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/{document_id}/content")
def content(document_id: str, request: Request, x_admin_token: str | None = Header(None)):
    row = detail(document_id, request, x_admin_token)
    try:
        data = LocalStorage().get(row["checksum"])
    except (OSError, ValueError):
        raise HTTPException(503, "Content unavailable") from None
    disposition = "inline" if row["source_classification"] == "SYNTHETIC_BASELINE" else "attachment"
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'{disposition}; filename="{row["filename"]}"',
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox",
        "Cache-Control": "private, no-store"})


@router.post("", response_model=UploadResult)
async def upload(request: Request, x_admin_token: str | None = Header(None)):
    admin(request, x_admin_token)
    if request.headers.get("content-type", "").split(";")[0] != "multipart/form-data":
        raise HTTPException(415, "Expected multipart form")
    async def limited_body():
        length = 0
        async for chunk in request.stream():
            length += len(chunk)
            if length > MAX_BYTES + 65536:
                raise MultiPartException("Upload exceeds limit")
            yield chunk
    try:
        form = await MultiPartParser(request.headers, limited_body(), max_files=1, max_fields=1,
                                     max_part_size=32768).parse()
    except MultiPartException as exc:
        raise HTTPException(413 if exc.message == "Upload exceeds limit" else 422, "Invalid or oversized upload") from None
    try:
        file, raw = form.get("file"), form.get("metadata")
        if not isinstance(file, UploadFile) or not isinstance(raw, str):
            raise HTTPException(422, "Expected file and metadata")
        try:
            meta = DocumentInput.model_validate_json(raw)
        except ValidationError:
            raise HTTPException(422, "Invalid document metadata") from None
        if (meta.filename != file.filename or meta.source_classification != "USER_UPLOADED"
                or meta.access_scope != "ADMIN"):
            raise HTTPException(422, "Expected matching filename and private upload classification")
        data = await file.read(MAX_BYTES + 1)
        try:
            return await run_in_threadpool(ingest, request.app.state.db.sql, LocalStorage(), meta, data,
                                           request.state.trace_id, file.content_type or "")
        except Rejection as exc:
            raise HTTPException(exc.code, f"{exc} (job {exc.job_id})") from None
    finally:
        await form.close()
