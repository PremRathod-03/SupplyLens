"""Typed, question-only grounded generation routes."""
from fastapi import APIRouter, Request

from app.grounded_generation.provider import MODEL, availability
from app.grounded_generation.schemas import QueryRequest, VerifiedAnswer
from app.grounded_generation.service import answer_question

router = APIRouter(prefix="/api/v1/query", tags=["grounded-generation"])


@router.get("/config")
def config(request: Request):
    ok, reason = availability(request.app.state.settings)
    return {"available": ok, "provider": "groq_free", "model": MODEL,
            "reason": reason, "free_plan_confirmation_required": True,
            "max_output_tokens": 1000, "max_provider_attempts": 2}


@router.post("", response_model=VerifiedAnswer)
def query(body: QueryRequest, request: Request):
    return answer_question(body, request)
