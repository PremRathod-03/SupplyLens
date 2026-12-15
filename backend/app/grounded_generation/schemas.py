"""Question, provider draft and verified answer contracts."""
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.adaptive_retrieval.fusion_schemas import UnifiedEvidence


class AnswerStatus(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNANSWERABLE = "UNANSWERABLE"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    UNSUPPORTED = "UNSUPPORTED"
    ERROR = "ERROR"


class ConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    resolved_entities: dict[str, list[str]] = Field(default_factory=dict)
    operational_version: int | None = None


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)
    history: list[ConversationTurn] = Field(default_factory=list, max_length=3)


class DraftFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=700)
    evidence_ids: list[str] = Field(min_length=1, max_length=5)
    support_excerpt: str = Field(max_length=700)


class DraftAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: AnswerStatus
    findings: list[DraftFinding] = Field(max_length=12)
    recommendations: list[DraftFinding] = Field(max_length=3)
    limitations: list[str] = Field(max_length=12)
    missing_evidence: list[str] = Field(max_length=12)


class ProviderUsage(BaseModel):
    provider: str
    model: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0


class VerifiedAnswer(BaseModel):
    status: AnswerStatus
    answer_text: str
    findings: list[DraftFinding] = Field(default_factory=list)
    recommendations: list[DraftFinding] = Field(default_factory=list)
    human_approval_required: bool = True
    limitations: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    freshness_warnings: list[str] = Field(default_factory=list)
    selected_route: list[str] = Field(default_factory=list)
    resolved_entities: dict[str, list[str]] = Field(default_factory=dict)
    evidence: list[UnifiedEvidence] = Field(default_factory=list)
    dataset_versions: list[str] = Field(default_factory=list)
    operational_version_start: int | None = None
    operational_version_end: int | None = None
    snapshot_consistent: bool = False
    trace_id: str
    provider: ProviderUsage | None = None
    model_generated: bool = False
    repair_attempts: int = 0
    repair_method: str | None = None
    validation_errors: list[str] = Field(default_factory=list)
    latency_ms: dict[str, float] = Field(default_factory=dict)
    context_token_accuracy: str = "ESTIMATE"
    context_estimated_tokens: int = 0
    context_omitted_evidence: int = 0
    citation_locators: dict[str, dict[str, Any]] = Field(default_factory=dict)
