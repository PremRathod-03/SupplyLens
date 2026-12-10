"""Chunk and tokenizer audit command."""
# ruff: noqa: E701,E702
import argparse

from app.retrieval.tokenization import TOKENIZER_VERSION, tokenize


def main():
    parser=argparse.ArgumentParser(); parser.add_argument("--tokenizer",action="store_true"); args=parser.parse_args()
    if args.tokenizer:
        samples=["S014 SKU023 WH001 SH0001", "Clause 2.4 — delivery within 14 days", "INR 12,450.00"]
        print({"tokenizer": TOKENIZER_VERSION, "samples": [(s, tokenize(s)) for s in samples]})
    else: print("Chunk audit requires the active database; use retrieval-summary for persisted counts.")
if __name__ == "__main__": main()
