"""Question-only public adaptive retrieval API; no executable plans accepted."""
from time import perf_counter

from fastapi import APIRouter, Request

from app.adaptive_retrieval.execute import orchestrate
from app.adaptive_retrieval.fusion_schemas import FusionPacket
from app.adaptive_retrieval.packet import fuse_question
from app.adaptive_retrieval.router import route
from app.adaptive_retrieval.schemas import OrchestrationResult, Plan, Question

router = APIRouter(prefix="/api/v1/retrieval", tags=["adaptive-retrieval"])


@router.get("/router/config")
def config():
    return {"routing_method": "RULE_FIRST_V1", "llm_assisted": "UNAVAILABLE",
            "reason": "No eligible model provider is configured in the local environment",
            "access_scope": "LOCAL_DEMO", "max_tasks": 6, "max_parallel": 3,
            "max_expansion": 3, "deadline_seconds": 45}


@router.post("/plan", response_model=Plan)
def plan(body: Question, request: Request):
    with request.app.state.db.sql.connect() as db:
        return route(db, body.question, request.app.state.clock.effective_date)


@router.post("/orchestrate", response_model=OrchestrationResult)
def execute(body: Question, request: Request):
    started = perf_counter()
    with request.app.state.db.sql.connect() as db:
        proposed = route(db, body.question, request.app.state.clock.effective_date)
    routing_ms = round((perf_counter() - started) * 1000, 3)
    return orchestrate(proposed, request, request.state.trace_id, routing_ms)


@router.post("/fuse", response_model=FusionPacket)
def fuse(body: Question, request: Request):
    return fuse_question(body, request, request.state.trace_id)
