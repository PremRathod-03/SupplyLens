"""Build the persisted sparse index manifest."""
# ruff: noqa: E701,E702
import argparse
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import text

from app.config import Settings
from app.db.connections import Connections
from app.retrieval.bm25 import BM25Index
from app.retrieval.context import DOCUMENT_CONTEXT_VERSION, document_search_input
from app.retrieval.service import _rows


def main():
    parser=argparse.ArgumentParser(); parser.add_argument("--profile",default="dev"); parser.parse_args()
    c=Connections(Settings())
    with c.sql.begin() as db:
        rows = _rows(db, "LOCAL_DEMO")
        idx = BM25Index(
            [(str(row["chunk_id"]), document_search_input(row)) for row in rows]
        )
        checksum = sha256(
            DOCUMENT_CONTEXT_VERSION.encode()
            + "".join(
                f"{row['chunk_id']}:{document_search_input(row)}" for row in rows
            ).encode()
        ).hexdigest()
        db.execute(text("UPDATE sparse_index_runs SET is_current=false WHERE chunk_config='parent-child-1.0' AND tokenizer_version=:token"), {"token":idx.tokenizer_version})
        db.execute(text("INSERT INTO sparse_index_runs(index_id,chunk_config,tokenizer_version,k1,b,document_count,average_document_length,vocabulary_size,corpus_checksum,status,is_current) VALUES (:id,'parent-child-1.0',:token,:k1,:b,:n,:avg,:v,:sum,'READY',true)"), {"id":uuid4().hex,"token":idx.tokenizer_version,"k1":idx.k1,"b":idx.b,"n":len(rows),"avg":idx.avgdl,"v":idx.vocabulary_size,"sum":checksum})
    c.close(); print({"documents":len(rows),"vocabulary":idx.vocabulary_size,"checksum":checksum})
if __name__ == "__main__": main()
