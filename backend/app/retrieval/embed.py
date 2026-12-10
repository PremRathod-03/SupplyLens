"""Embedding processing command."""
# ruff: noqa: E701,E702
import argparse

from app.config import Settings
from app.db.connections import Connections
from app.providers.local.bge import BGEEmbeddingProvider
from app.retrieval.embedding_jobs import embed_chunks


def main():
    parser=argparse.ArgumentParser(); parser.add_argument("--profile",default="dev"); parser.add_argument("--document-id",action="append"); args=parser.parse_args()
    c=Connections(Settings()); print(embed_chunks(c.sql, BGEEmbeddingProvider(), document_ids=args.document_id)); c.close()
if __name__ == "__main__": main()
