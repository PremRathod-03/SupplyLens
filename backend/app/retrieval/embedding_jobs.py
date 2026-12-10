"""Resumable embedding job orchestration; model is loaded once per process."""
# ruff: noqa: E701,E702
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import Engine, text

from app.providers.embedding import EmbeddingProvider


def embed_chunks(engine: Engine, provider: EmbeddingProvider, scope: str = "LOCAL_DEMO", chunk_config: str = "parent-child-1.0", document_ids: list[str] | None = None) -> dict:
    run_id = uuid4().hex
    meta = provider.metadata
    with engine.begin() as db:
        id_clause = " AND c.document_id = ANY(:ids)" if document_ids else ""
        rows = db.execute(text(f"""SELECT c.chunk_id,c.document_id,c.text,c.access_scope,c.source_classification
          FROM document_chunks c JOIN document_processing_runs p ON p.run_id=c.run_id AND p.is_current
          JOIN document_versions v ON v.document_id=c.document_id
          WHERE c.chunk_type='CHILD' AND c.processing_status='CHUNKED' AND c.access_scope=:scope AND v.is_current{id_clause}"""), {"scope": scope, "ids": document_ids}).mappings().all()
        db.execute(text("INSERT INTO embedding_runs(run_id,chunk_config,model_name,model_revision,tokenizer_revision,dimensions,normalization,device,status,attempted) VALUES (:id,:config,:model,:rev,:tok,:dim,:norm,:device,'EMBEDDING',:n)"), {"id":run_id,"config":chunk_config,"model":meta.model_name,"rev":meta.model_revision,"tok":meta.tokenizer_revision,"dim":meta.dimensions,"norm":meta.normalization,"device":meta.device,"n":len(rows)})
        pending = []
        skipped = 0
        for row in rows:
            digest = sha256(str(row["text"]).encode()).hexdigest()
            exists = db.execute(text("SELECT 1 FROM chunk_embeddings WHERE chunk_id=:chunk AND chunk_config=:config AND model_name=:model AND model_revision=:rev AND input_digest=:digest AND status='EMBEDDED'"), {"chunk":row["chunk_id"],"config":chunk_config,"model":meta.model_name,"rev":meta.model_revision,"digest":digest}).first()
            if exists: skipped += 1
            else: pending.append((row, digest))
        embedded = 0
        for offset in range(0, len(pending), 8):
            batch = pending[offset:offset+8]
            results = provider.embed_documents([str(x[0]["text"]) for x in batch])
            for (row, digest), result in zip(batch, results):
                if len(result.values) != meta.dimensions: raise ValueError("embedding dimensionality mismatch")
                db.execute(text("""INSERT INTO chunk_embeddings(embedding_id,chunk_id,document_id,run_id,chunk_config,model_name,model_revision,tokenizer_revision,dimensions,normalization,input_digest,vector,access_scope,source_classification,status)
                  VALUES (:id,:chunk,:doc,:run,:config,:model,:rev,:tok,:dim,:norm,:digest,CAST(:vector AS vector),:scope,:source,'EMBEDDED')
                  ON CONFLICT(chunk_id,chunk_config,model_name,model_revision) DO NOTHING"""), {"id":uuid4().hex,"chunk":row["chunk_id"],"doc":row["document_id"],"run":run_id,"config":chunk_config,"model":meta.model_name,"rev":meta.model_revision,"tok":meta.tokenizer_revision,"dim":meta.dimensions,"norm":meta.normalization,"digest":digest,"vector":"["+",".join(map(str,result.values))+"]","scope":row["access_scope"],"source":row["source_classification"]})
                embedded += 1
        db.execute(text("UPDATE embedding_runs SET is_current=false WHERE chunk_config=:config AND model_name=:model AND model_revision=:rev"), {"config": chunk_config, "model": meta.model_name, "rev": meta.model_revision})
        db.execute(text("UPDATE embedding_runs SET status='EMBEDDED',embedded=:embedded,skipped=:skipped,completed_at=now(),is_current=true WHERE run_id=:run"), {"embedded":embedded,"skipped":skipped,"run":run_id})
    return {"run_id":run_id,"attempted":len(rows),"embedded":embedded,"skipped":skipped,"model":meta.model_name,"dimensions":meta.dimensions,"device":meta.device}
