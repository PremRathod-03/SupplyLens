import hashlib
import json
import time
from uuid import uuid4

from sqlalchemy import Engine, text

from app.documents.chunking import CONFIG_VERSION, TOKENIZER, chunk_sections
from app.documents.normalization import normalize_text
from app.documents.sections import identify_sections
from app.documents.tables import table_text
from app.providers.extraction import ExtractionProvider
from app.providers.local.pymupdf_extractor import VERSION as EXTRACTOR_VERSION
from app.providers.local.pymupdf_extractor import PyMuPDFExtractor
from app.providers.storage import LocalStorage

NORMALIZATION_VERSION = "conservative-1.0"


def process_document(engine: Engine, storage: LocalStorage, document_id: str,
                     extractor: ExtractionProvider | None = None, trace_id: str = "cli") -> dict:
    extractor = extractor or PyMuPDFExtractor()
    with engine.connect() as db:
        metadata = db.execute(text("""SELECT v.*,d.checksum,d.document_type,d.source_type
            FROM document_versions v JOIN documents d USING(document_id) WHERE v.document_id=:id"""),
                              {"id": document_id}).mappings().first()
    if metadata is None:
        raise ValueError("Document not found")
    data = storage.get(metadata["checksum"])
    run_id = uuid4().hex
    started = time.perf_counter()
    with engine.begin() as db:
        existing = db.execute(text("""SELECT run_id,status FROM document_processing_runs
            WHERE document_id=:id AND checksum=:checksum AND extractor_version=:extractor
            AND normalization_version=:normalization AND chunking_config_version=:chunking
            ORDER BY started_at DESC LIMIT 1"""),
                          {"id": document_id, "checksum": metadata["checksum"], "extractor": EXTRACTOR_VERSION,
                           "normalization": NORMALIZATION_VERSION, "chunking": CONFIG_VERSION}).mappings().first()
        if existing and existing["status"] == "CHUNKED":
            return {"run_id": existing["run_id"], "document_id": document_id, "status": "CHUNKED", "duplicate": True}
        db.execute(text("""INSERT INTO document_processing_runs
            (run_id,document_id,checksum,extractor_version,normalization_version,chunking_config_version,status,current_step)
            VALUES(:run,:id,:checksum,:extractor,:normalization,:chunking,'EXTRACTING','EXTRACTING')"""),
               {"run": run_id, "id": document_id, "checksum": metadata["checksum"],
                "extractor": EXTRACTOR_VERSION, "normalization": NORMALIZATION_VERSION, "chunking": CONFIG_VERSION})
    try:
        result = extractor.extract(data, metadata["checksum"])
        with engine.begin() as db:
            db.execute(text("UPDATE document_processing_runs SET current_step='CHUNKING',status=:status,extraction_coverage=:coverage,warnings=:warnings,duration_ms=:duration WHERE run_id=:run"),
                       {"run": run_id, "status": "EXTRACTED" if not result.warnings else "PARTIAL",
                        "coverage": sum(bool(page.raw_text.strip()) for page in result.pages) / max(1, len(result.pages)),
                        "warnings": json.dumps(list(result.warnings)), "duration": result.duration_ms})
            all_sections: list[dict] = []
            for page in result.pages:
                normalized = normalize_text(page.raw_text)
                db.execute(text("""INSERT INTO extraction_pages(run_id,page_number,width,height,raw_text,normalized_text,status,warnings)
                    VALUES(:run,:page,:width,:height,:raw,:normalized,:status,:warnings)"""),
                           {"run": run_id, "page": page.page, "width": page.width, "height": page.height,
                            "raw": page.raw_text, "normalized": normalized, "status": page.status,
                            "warnings": json.dumps(list(page.warnings))})
                for block in page.blocks:
                    db.execute(text("""INSERT INTO extraction_blocks(run_id,page_number,block_index,reading_order,text,x0,y0,x1,y1,font_size)
                        VALUES(:run,:page,:index,:order,:text,:x0,:y0,:x1,:y1,:size)"""),
                               {"run": run_id, "page": page.page, "index": block.block_index, "order": block.reading_order,
                                "text": block.text, "x0": block.bbox[0], "y0": block.bbox[1], "x1": block.bbox[2],
                                "y1": block.bbox[3], "size": block.font_size})
                for section in identify_sections(normalized, metadata["document_type"]):
                    all_sections.append({**section, "page": page.page})
            for table in result.tables:
                db.execute(text("""INSERT INTO extracted_tables(run_id,table_id,page_number,bbox,headers,rows)
                    VALUES(:run,:table,:page,:bbox,:headers,:rows)"""),
                           {"run": run_id, "table": table["table_id"], "page": table["page"],
                            "bbox": json.dumps(table["bbox"]), "headers": json.dumps(table["headers"]),
                            "rows": json.dumps(table["rows"])})
                all_sections.append({"title": "Table " + table["table_id"], "clause_id": None,
                                     "lines": [table_text(table)], "page": table["page"]})
            chunks = chunk_sections(document_id, metadata["version"], all_sections,
                                    processing_version=EXTRACTOR_VERSION)
            for chunk in chunks:
                db.execute(text("""INSERT INTO document_chunks
                    (chunk_id,run_id,document_id,chunk_type,parent_chunk_id,sequence,section_title,clause_id,text,
                     token_count,tokenizer,token_accuracy,page_start,page_end,raw_refs,table_ref,content_checksum,
                     access_scope,source_classification,processing_status)
                    VALUES(:chunk,:run,:id,:type,:parent,:sequence,:section,:clause,:text,:tokens,:tokenizer,'ESTIMATE',
                    :start,:end,:refs,:table,:checksum,:scope,:source,'CHUNKED')"""),
                           {"chunk": chunk.chunk_id, "run": run_id, "id": document_id, "type": chunk.chunk_type,
                            "parent": chunk.parent_chunk_id, "sequence": chunk.sequence, "section": chunk.section_title,
                            "clause": chunk.clause_id, "text": chunk.text, "tokens": chunk.token_count,
                            "tokenizer": TOKENIZER, "start": chunk.page_start, "end": chunk.page_end,
                            "refs": json.dumps(chunk.raw_refs), "table": chunk.table_ref,
                            "checksum": hashlib.sha256(chunk.text.encode()).hexdigest(),
                            "scope": metadata["access_scope"], "source": metadata["source_classification"]})
            parents = sum(c.chunk_type == "PARENT" for c in chunks)
            children = sum(c.chunk_type == "CHILD" for c in chunks)
            db.execute(text("""UPDATE document_processing_runs SET is_current=false
                WHERE document_id=:id AND run_id<>:run"""), {"id": document_id, "run": run_id})
            db.execute(text("""UPDATE document_processing_runs SET status='CHUNKED',current_step='COMPLETE',
                parent_count=:parents,child_count=:children,completed_at=now(),duration_ms=:duration,is_current=true
                WHERE run_id=:run"""), {"run": run_id, "parents": parents, "children": children,
                                        "duration": round((time.perf_counter() - started) * 1000)})
        return {"run_id": run_id, "document_id": document_id, "status": "CHUNKED", "duplicate": False}
    except Exception as exc:
        with engine.begin() as db:
            db.execute(text("""UPDATE document_processing_runs SET status='FAILED',current_step='FAILED',
                error=:error,completed_at=now(),duration_ms=:duration WHERE run_id=:run"""),
                       {"run": run_id, "error": str(exc)[:500], "duration": round((time.perf_counter() - started) * 1000)})
        raise
