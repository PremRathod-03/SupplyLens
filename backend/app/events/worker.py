"""PostgreSQL outbox worker with durable claim and fencing transactions."""

import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Engine, text

from app.config import Settings
from app.events.risk_persistence import persist_risk_projections
from app.graph_retrieval.sync import process_graph_outbox

SAFE_ERROR = re.compile(r"(password|token|secret|authorization|postgresql://)[^\s,)]*", re.I)


def _safe_error(error: Exception) -> str:
    return type(error).__name__ + ": processing failed"


def _claim(engine: Engine, limit: int) -> list[dict]:
    owner = f"worker-{uuid4().hex}"
    with engine.begin() as db:
        db.execute(text("""UPDATE phase2_outbox SET status='FAILED',failed_at=now(),
            leased_until=NULL,lease_owner=NULL,last_error='Retry limit exhausted'
            WHERE attempts>=max_attempts AND (status='PENDING' OR
            (status='PROCESSING' AND leased_until<now()))"""))
        rows = db.execute(text("""
            SELECT job_id,event_id,attempts,max_attempts FROM phase2_outbox
            WHERE (status='PENDING' OR (status='PROCESSING' AND leased_until < now()))
              AND available_at <= now() ORDER BY available_at
            FOR UPDATE SKIP LOCKED LIMIT :limit
        """), {"limit": limit}).mappings().all()
        claims = []
        for row in rows:
            token = f"{owner}:{uuid4().hex}"
            changed = db.execute(text("""
                UPDATE phase2_outbox SET status='PROCESSING', attempts=attempts+1,
                    lease_owner=:owner, leased_until=now()+interval '60 seconds'
                WHERE job_id=:job AND (status='PENDING' OR (status='PROCESSING' AND leased_until < now()))
            """), {"job": row["job_id"], "owner": token}).rowcount
            if changed:
                claims.append({"job_id": row["job_id"], "event_id": row["event_id"], "owner": token, "attempts": row["attempts"] + 1, "max_attempts": row["max_attempts"]})
        return claims


def _fail(engine: Engine, claim: dict, error: Exception) -> None:
    with engine.begin() as db:
        db.execute(text("""
            UPDATE phase2_outbox
            SET status=CASE WHEN attempts >= max_attempts THEN 'FAILED' ELSE 'PENDING' END,
                available_at=now()+make_interval(secs => LEAST(900, 30 * power(2, attempts-1))),
                leased_until=NULL, lease_owner=NULL,
                failed_at=CASE WHEN attempts >= max_attempts THEN now() ELSE NULL END,
                last_error=:error
            WHERE job_id=:job AND lease_owner=:owner AND status='PROCESSING'
        """), {"job": claim["job_id"], "owner": claim["owner"], "error": _safe_error(error)})


def _process_one(engine: Engine, claim: dict) -> bool:
    try:
        with engine.begin() as db:
            row = db.execute(text("""
                SELECT o.lease_owner,o.leased_until,e.operational_version,e.occurred_at
                FROM phase2_outbox o JOIN phase2_events e USING(event_id)
                WHERE o.job_id=:job AND o.status='PROCESSING' AND o.lease_owner=:owner FOR UPDATE
            """), {"job": claim["job_id"], "owner": claim["owner"]}).mappings().one_or_none()
            if row is None or row["leased_until"] <= datetime.now(row["leased_until"].tzinfo):
                return False
            current = db.execute(text("SELECT coalesce(max(version),0) FROM operational_state WHERE status='CURRENT'")).scalar_one()
            if int(row["operational_version"]) < int(current):
                raise RuntimeError("stale projection claim")
            db.execute(text("""
                UPDATE inventory_snapshots s SET
                    on_hand=(SELECT coalesce(sum(quantity_delta),0) FROM inventory_ledger l WHERE l.sku_id=s.sku_id AND l.warehouse_id=s.warehouse_id),
                    reserved=(SELECT coalesce(sum(quantity),0) FROM inventory_reservations r WHERE r.sku_id=s.sku_id AND r.warehouse_id=s.warehouse_id AND r.status='ACTIVE')
            """))
            persist_risk_projections(db, version=int(row["operational_version"]), effective_at=row["occurred_at"])
            db.execute(text("""
                INSERT INTO projection_sync_state(projection,last_event_id,synchronized_at) VALUES ('inventory',:event,now())
                ON CONFLICT (projection) DO UPDATE SET last_event_id=excluded.last_event_id,synchronized_at=excluded.synchronized_at
            """), {"event": f"B2-{claim['event_id']}"})
            changed = db.execute(text("""
                UPDATE phase2_outbox SET status='COMPLETED',leased_until=NULL,lease_owner=NULL,last_error=NULL
                WHERE job_id=:job AND lease_owner=:owner AND status='PROCESSING'
            """), {"job": claim["job_id"], "owner": claim["owner"]}).rowcount
            return bool(changed)
    except Exception as error:
        _fail(engine, claim, error)
        return False


def process_outbox(
    engine: Engine, limit: int = 20, graph_driver=None,
    graph_settings: Settings | None = None,
) -> dict:
    claims = _claim(engine, limit)
    completed = sum(_process_one(engine, claim) for claim in claims)
    result = {"processed": len(claims), "completed": completed, "failed": len(claims) - completed, "processed_at": datetime.now(timezone.utc).isoformat()}
    if graph_driver is not None:
        result["graph_projection"] = process_graph_outbox(
            engine, graph_driver, settings=graph_settings, limit=limit
        )
    return result
