"""Typed graph API with named tools only; arbitrary Cypher is never accepted."""

import logging
from time import perf_counter

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError

from app.graph_retrieval.provider import GraphProvider
from app.graph_retrieval.registry import list_graph_tools
from app.graph_retrieval.schemas import GraphExecutionRequest, GraphToolResponse
from app.graph_retrieval.sync import graph_status
from app.graph_retrieval.tools import execute_graph_tool

router = APIRouter(prefix="/api/v1/retrieval/graph", tags=["knowledge-graph-retrieval"])
logger = logging.getLogger("uvicorn.error")


@router.get("/tools")
def tools():
    return {"access_scope": "LOCAL_DEMO", "tools": list_graph_tools()}


@router.get("/status")
def status(request: Request):
    started = perf_counter()
    try:
        value = graph_status(request.app.state.db.sql, request.app.state.db.graph,
                             settings=request.app.state.settings)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Graph source status is unavailable") from exc
    return {**value, "trace_id": request.state.trace_id,
            "latency_ms": round((perf_counter() - started) * 1000, 3)}


@router.post("/execute", response_model=GraphToolResponse)
def execute(body: GraphExecutionRequest, request: Request):
    started = perf_counter()
    freshness_state = "UNAVAILABLE"
    try:
        with request.app.state.db.sql.connect() as db:
            state = graph_status(request.app.state.db.sql, request.app.state.db.graph,
                                 settings=request.app.state.settings)
            freshness_state = state["state"]
            provider = GraphProvider(
                request.app.state.db.graph,
                projection_id=request.app.state.settings.neo4j_projection_id,
                database=request.app.state.settings.neo4j_database,
                timeout_seconds=request.app.state.settings.request_timeout,
            )
            result = execute_graph_tool(
                db, provider, state, body.tool_name, body.parameters,
                effective_date=request.app.state.clock.effective_date,
            )
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Graph canonical source is unavailable") from exc
    except Exception:
        logger.exception("graph retrieval failed", extra={"trace_id": request.state.trace_id})
        return GraphToolResponse(
            state="EXECUTION_FAILED", trace_id=request.state.trace_id,
            tool_name=body.tool_name, latency_ms=round((perf_counter() - started) * 1000, 3),
            freshness_state=freshness_state, error_classification="GRAPH_QUERY_FAILED",
            limitations=["The graph retrieval request could not be completed."],
        )
    result["trace_id"] = request.state.trace_id
    result["latency_ms"] = round((perf_counter() - started) * 1000, 3)
    return GraphToolResponse(**result)
