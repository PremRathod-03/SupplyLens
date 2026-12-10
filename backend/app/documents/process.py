import argparse
import json
import time
from collections import Counter

from sqlalchemy import create_engine, text

from app.config import Settings
from app.documents.processing import process_document
from app.providers.storage import LocalStorage


def run(profile: str, selected: list[str] | None = None) -> dict:
    settings = Settings()
    engine = create_engine(settings.database_url)
    try:
        with engine.connect() as db:
            params = {}
            condition = "v.access_scope='LOCAL_DEMO' AND v.source_classification='SYNTHETIC_BASELINE'"
            if selected:
                condition += " AND v.document_id = ANY(:ids)"
                params["ids"] = selected
            records = db.execute(text("SELECT v.document_id FROM document_versions v WHERE " + condition +
                                      " ORDER BY v.document_id"), params).scalars().all()
        if profile == "dev":
            records = records[:30]
        started = time.perf_counter()
        statuses: Counter[str] = Counter()
        failures = []
        for document_id in records:
            try:
                result = process_document(engine, LocalStorage(), document_id)
                statuses[result["status"]] += 1
            except Exception as exc:
                statuses["FAILED"] += 1
                failures.append({"document_id": document_id, "error": str(exc)[:500]})
        return {"profile": profile, "attempted": len(records), "statuses": dict(statuses),
                "failures": failures, "duration_ms": round((time.perf_counter() - started) * 1000)}
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=["dev", "full"], default="dev")
    parser.add_argument("--document-id", action="append", default=[])
    args = parser.parse_args()
    print(json.dumps(run(args.profile, args.document_id or None)))
