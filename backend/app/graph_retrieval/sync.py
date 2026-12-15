"""Durable graph projection jobs and freshness classification."""

import re
from hashlib import sha256
from time import perf_counter
from uuid import uuid4

from neo4j import Driver
from sqlalchemy import Engine, text

from app.config import Settings
from app.db.connections import Connections
from app.graph_retrieval.canonical import load_snapshot
from app.graph_retrieval.projector import GraphProjector

_ADVISORY_LOCK = 604_731_052
_SAFE_ERROR = re.compile(r"(password|token|secret|authorization|bolt://)[^\s,)]*", re.I)


def _safe_error(error: Exception) -> str:
    return type(error).__name__ + ": processing failed"


def _current_versions(db) -> tuple[str | None, int]:
    dataset = db.execute(text("SELECT max(dataset_version) FROM dataset_manifests")).scalar_one_or_none()
    version = db.execute(text(
        "SELECT coalesce(max(version),0) FROM operational_state WHERE status='CURRENT'"
    )).scalar_one()
    return (str(dataset) if dataset else None, int(version))


def queue_initial_projection(
    engine: Engine, *, settings: Settings | None = None, retry_failed: bool = False
) -> dict:
    config = settings or Settings()
    with engine.begin() as db:
        dataset_version, operational_version = _current_versions(db)
        if dataset_version is None:
            raise RuntimeError("Canonical dataset manifest is unavailable")
        suffix = sha256(f"{dataset_version}:{operational_version}".encode()).hexdigest()[:16]
        projection = config.neo4j_projection_id
        job_id = f"GRAPH-INITIAL-{sha256(projection.encode()).hexdigest()[:8]}-{suffix}"
        db.execute(text("""
            INSERT INTO graph_projection_outbox(
                job_id,projection,requested_dataset_version,requested_operational_version,
                status,attempts,max_attempts,available_at)
            VALUES(:job,:projection,:dataset,:version,'PENDING',0,5,now())
            ON CONFLICT(job_id) DO UPDATE SET status='PENDING',attempts=0,
                available_at=now(),failed_at=NULL,last_error=NULL
            WHERE graph_projection_outbox.status IN ('FAILED','PENDING')
        """), {"job": job_id, "projection": projection, "dataset": dataset_version,
               "version": operational_version})
        retried = 0
        if retry_failed:
            retried = db.execute(text("""
                UPDATE graph_projection_outbox SET status='PENDING',attempts=0,
                    available_at=now(),failed_at=NULL,last_error=NULL
                WHERE status='FAILED' AND projection=:projection
            """), {"projection": projection}).rowcount or 0
        return {
            "job_id": job_id,
            "dataset_version": dataset_version,
            "operational_version": operational_version,
            "retried_failed_jobs": retried,
        }


def _claim(engine: Engine, limit: int, projection: str) -> list[dict]:
    owner = f"graph-worker-{uuid4().hex}"
    with engine.begin() as db:
        db.execute(text("""UPDATE graph_projection_outbox SET status='FAILED',failed_at=now(),
            leased_until=NULL,lease_owner=NULL,last_error='Retry limit exhausted'
            WHERE projection=:projection AND attempts>=max_attempts AND (status='PENDING' OR
            (status='PROCESSING' AND leased_until<now()))"""), {"projection": projection})
        rows = db.execute(text("""
            SELECT job_id,projection,requested_dataset_version,requested_operational_version,
                   attempts,max_attempts
            FROM graph_projection_outbox
            WHERE projection=:projection
              AND (status='PENDING' OR (status='PROCESSING' AND leased_until<now()))
              AND available_at<=now()
            ORDER BY requested_operational_version,created_at
            FOR UPDATE SKIP LOCKED LIMIT :limit
        """), {"projection": projection, "limit": max(1, min(limit, 20))}).mappings().all()
        claims = []
        for row in rows:
            token = f"{owner}:{uuid4().hex}"
            changed = db.execute(text("""
                UPDATE graph_projection_outbox SET status='PROCESSING',attempts=attempts+1,
                    lease_owner=:owner,leased_until=now()+interval '90 seconds'
                WHERE job_id=:job AND projection=:projection
                  AND (status='PENDING' OR (status='PROCESSING' AND leased_until<now()))
            """), {"job": row["job_id"], "projection": projection, "owner": token}).rowcount
            if changed:
                claims.append({**dict(row), "owner": token, "attempts": int(row["attempts"]) + 1})
        return claims


def _process_one(engine: Engine, driver: Driver, claim: dict, settings: Settings) -> dict:
    started = perf_counter()
    try:
        # A session advisory lock fences overlapping workers; the Neo4j write itself
        # remains one atomic transaction, with UNWIND rows bounded by batch_size.
        with engine.connect() as lock_db:
            lock_db.execute(text("SELECT pg_advisory_lock(:key)"), {"key": _ADVISORY_LOCK})
            lock_db.commit()
            try:
                with engine.connect() as db:
                    still_owned = db.execute(text("""
                        SELECT 1 FROM graph_projection_outbox
                        WHERE job_id=:job AND projection=:projection
                          AND status='PROCESSING' AND lease_owner=:owner
                    """), {"job": claim["job_id"], "projection": settings.neo4j_projection_id,
                           "owner": claim["owner"]}).scalar_one_or_none()
                if still_owned is None:
                    return {"status": "SUPERSEDED", "job_id": claim["job_id"]}
                with engine.connect().execution_options(isolation_level="REPEATABLE READ") as source_db:
                    snapshot = load_snapshot(source_db)
                if snapshot.operational_version < int(claim["requested_operational_version"]):
                    raise RuntimeError("Canonical source is behind the requested graph event")
                projector = GraphProjector(
                    driver,
                    projection_id=settings.neo4j_projection_id,
                    database=settings.neo4j_database,
                    batch_size=settings.neo4j_batch_size,
                    timeout_seconds=settings.neo4j_sync_timeout,
                )
                projected = projector.project(snapshot)
                with engine.begin() as db:
                    owned = db.execute(text("""
                        SELECT 1 FROM graph_projection_outbox
                        WHERE job_id=:job AND projection=:projection
                          AND status='PROCESSING' AND lease_owner=:owner
                        FOR UPDATE
                    """), {"job": claim["job_id"], "projection": settings.neo4j_projection_id,
                           "owner": claim["owner"]}).scalar_one_or_none()
                    if owned is None:
                        return {"status": "SUPERSEDED", "job_id": claim["job_id"]}
                    db.execute(text("""
                        INSERT INTO graph_projection_state(
                            projection,dataset_version,operational_version,projection_version,
                            status,node_count,relationship_count,synchronized_at,last_error)
                        VALUES(:projection,:dataset,:op,:projection_version,'CURRENT',:nodes,:rels,now(),NULL)
                        ON CONFLICT(projection) DO UPDATE SET
                            dataset_version=excluded.dataset_version,
                            operational_version=excluded.operational_version,
                            projection_version=excluded.projection_version,status='CURRENT',
                            node_count=excluded.node_count,relationship_count=excluded.relationship_count,
                            synchronized_at=excluded.synchronized_at,last_error=NULL
                    """), {
                        "projection": settings.neo4j_projection_id,
                        "dataset": snapshot.dataset_version,
                        "op": snapshot.operational_version,
                        "projection_version": projected["projection_version"],
                        "nodes": projected["node_count"], "rels": projected["relationship_count"],
                    })
                    db.execute(text("""
                        UPDATE graph_projection_outbox SET status='COMPLETED',
                            completed_at=now(),leased_until=NULL,lease_owner=NULL,last_error=NULL
                        WHERE status IN ('PENDING','PROCESSING')
                          AND projection=:projection
                          AND requested_operational_version<=:version
                    """), {"projection": settings.neo4j_projection_id,
                           "version": snapshot.operational_version})
                return {
                    "status": "COMPLETED", "job_id": claim["job_id"], **projected,
                    "sync_latency_ms": round((perf_counter() - started) * 1000, 3),
                }
            finally:
                lock_db.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": _ADVISORY_LOCK})
                lock_db.commit()
    except Exception as error:
        safe_error = _safe_error(error)
        with engine.begin() as db:
            db.execute(text("""
                UPDATE graph_projection_outbox SET
                    status=CASE WHEN attempts>=max_attempts THEN 'FAILED' ELSE 'PENDING' END,
                    available_at=now()+make_interval(secs=>LEAST(900,30*power(2,attempts-1))),
                    leased_until=NULL,lease_owner=NULL,
                    failed_at=CASE WHEN attempts>=max_attempts THEN now() ELSE NULL END,
                    last_error=:error
                WHERE job_id=:job AND projection=:projection
                  AND lease_owner=:owner AND status='PROCESSING'
            """), {"job": claim["job_id"], "projection": settings.neo4j_projection_id,
                   "owner": claim["owner"], "error": safe_error})
            state = "FAILED" if claim["attempts"] >= claim["max_attempts"] else "STALE"
            db.execute(text("""
                INSERT INTO graph_projection_state(projection,status,last_error)
                VALUES(:projection,:status,:error)
                ON CONFLICT(projection) DO UPDATE SET status=:status,last_error=:error
            """), {"projection": settings.neo4j_projection_id, "status": state, "error": safe_error})
        return {"status": state, "job_id": claim["job_id"], "error": safe_error}


def process_graph_outbox(
    engine: Engine, driver: Driver, *, settings: Settings | None = None, limit: int = 1
) -> dict:
    config = settings or Settings()
    claims = _claim(engine, limit, config.neo4j_projection_id)
    results = [_process_one(engine, driver, claim, config) for claim in claims]
    return {
        "processed": len(claims),
        "completed": sum(row["status"] == "COMPLETED" for row in results),
        "failed": sum(row["status"] in {"FAILED", "STALE"} for row in results),
        "jobs": results,
    }


def graph_status(engine: Engine, driver: Driver, *, settings: Settings | None = None) -> dict:
    config = settings or Settings()
    with engine.connect() as db:
        dataset_version, operational_version = _current_versions(db)
        jobs = db.execute(text("""
            SELECT status,requested_dataset_version,requested_operational_version,
                   attempts,max_attempts,last_error
            FROM graph_projection_outbox WHERE projection=:projection
            ORDER BY created_at DESC LIMIT 100
        """), {"projection": config.neo4j_projection_id}).mappings().all()
        pending = [row for row in jobs if row["status"] in {"PENDING", "PROCESSING"}]
        failed = [row for row in jobs if row["status"] == "FAILED"]
    try:
        driver.verify_connectivity()
        with driver.session(database=config.neo4j_database) as session:
            row = session.run("""
                MATCH (p:SupplyLensGraphProjection {graph_projection:$projection})
                RETURN p.dataset_version AS dataset_version,
                       p.operational_version AS operational_version,
                       p.projection_version AS projection_version,
                       p.node_count AS node_count,p.relationship_count AS relationship_count,
                       p.synchronized_at AS synchronized_at,p.projection_status AS projection_status
            """, projection=config.neo4j_projection_id).single()
    except Exception:
        return {
            "state": "UNAVAILABLE", "access_scope": "LOCAL_DEMO",
            "canonical_dataset_version": dataset_version,
            "canonical_operational_version": operational_version,
            "projection_version": None, "projection_dataset_version": None,
            "projection_operational_version": None, "node_count": 0,
            "relationship_count": 0, "pending_jobs": len(pending),
            "last_error": "Neo4j is unavailable",
        }

    if row is None:
        state = "PENDING" if pending else ("FAILED" if failed else "STALE")
        projection = None
    else:
        projection = dict(row)
        matches = (
            projection["dataset_version"] == dataset_version
            and int(projection["operational_version"]) == operational_version
            and projection["projection_status"] == "CURRENT"
        )
        if any(int(job["requested_operational_version"]) > int(projection["operational_version"]) for job in pending):
            state = "PENDING"
        elif failed and max(int(job["requested_operational_version"]) for job in failed) > int(projection["operational_version"]):
            state = "FAILED"
        elif matches:
            state = "CURRENT"
        else:
            state = "STALE"
    return {
        "state": state,
        "access_scope": "LOCAL_DEMO",
        "canonical_dataset_version": dataset_version,
        "canonical_operational_version": operational_version,
        "projection_dataset_version": projection.get("dataset_version") if projection else None,
        "projection_operational_version": projection.get("operational_version") if projection else None,
        "projection_version": projection.get("projection_version") if projection else None,
        "node_count": projection.get("node_count", 0) if projection else 0,
        "relationship_count": projection.get("relationship_count", 0) if projection else 0,
        "synchronized_at": projection.get("synchronized_at") if projection else None,
        "pending_jobs": len(pending),
        "last_error": next((job["last_error"] for job in failed), None),
    }


def run_initial_projection(*, retry_failed: bool = False) -> dict:
    config = Settings()
    db = Connections(config)
    try:
        queued = queue_initial_projection(db.sql, settings=config, retry_failed=retry_failed)
        processed = process_graph_outbox(db.sql, db.graph, settings=config, limit=20)
        return {"queued": queued, "processed": processed}
    finally:
        db.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Build the managed SupplyLens Neo4j projection")
    parser.add_argument("--retry-failed", action="store_true")
    options = parser.parse_args()
    print(run_initial_projection(retry_failed=options.retry_failed))
