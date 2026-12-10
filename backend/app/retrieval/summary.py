from sqlalchemy import text

from app.config import Settings
from app.db.connections import Connections

c=Connections(Settings())
with c.sql.connect() as db:
 print(dict(db.execute(text("SELECT count(*) AS embeddings, count(DISTINCT document_id) AS documents FROM chunk_embeddings WHERE status='EMBEDDED'")).mappings().one()))
 print(dict(db.execute(text("SELECT count(*) AS indexes FROM sparse_index_runs WHERE status='READY'")).mappings().one()))
c.close()
