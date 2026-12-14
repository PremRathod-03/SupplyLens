"""Typed structured retrieval API; no client-supplied SQL endpoint is exposed."""

from time import perf_counter

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.structured_retrieval.entities import ENTITY_SPECS, resolve_entity
from app.structured_retrieval.registry import TOOL_REGISTRY, list_tools
from app.structured_retrieval.schemas import (
    EntityResolutionRequest,
    EntityResolutionResponse,
    RetrievalState,
    StructuredToolResponse,
    ToolExecutionRequest,
)
from app.structured_retrieval.tools import execute_tool

router = APIRouter(prefix="/api/v1/retrieval/sql", tags=["structured-retrieval"])


@router.get("/tools")
def tools():
    return {"access_scope": "LOCAL_DEMO", "tools": list_tools()}


@router.post("/execute", response_model=StructuredToolResponse)
def execute(body: ToolExecutionRequest, request: Request):
    definition = TOOL_REGISTRY.get(body.tool_name)
    if definition is None:
        return StructuredToolResponse(
            state=RetrievalState.REJECTED_QUERY,
            trace_id=request.state.trace_id,
            tool_name=body.tool_name,
            error_classification="UNKNOWN_TOOL",
            latency_ms=0,
        )
    try:
        params = definition.input_model.model_validate(body.parameters)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="Invalid tool parameters") from exc
    try:
        with request.app.state.db.sql.connect() as db:
            result = execute_tool(
                db,
                body.tool_name,
                params.model_dump(mode="python", exclude_none=True),
                effective_date=request.app.state.clock.effective_date,
            )
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Structured business data is unavailable") from exc
    return StructuredToolResponse(
        **result,
        trace_id=request.state.trace_id,
        tool_name=body.tool_name,
    )


@router.post("/resolve-entities", response_model=EntityResolutionResponse)
def resolve(body: EntityResolutionRequest, request: Request):
    if body.entity_type not in ENTITY_SPECS:
        raise HTTPException(status_code=422, detail="Unsupported entity type")
    started = perf_counter()
    try:
        with request.app.state.db.sql.connect() as db:
            result = resolve_entity(db, body.entity_type, body.reference, body.version)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Structured business data is unavailable") from exc
    return EntityResolutionResponse(
        **result,
        trace_id=request.state.trace_id,
        entity_type=body.entity_type,
        reference=body.reference,
        latency_ms=round((perf_counter() - started) * 1000, 3),
    )
