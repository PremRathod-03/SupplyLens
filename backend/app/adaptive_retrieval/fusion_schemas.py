"""Typed, source-preserving evidence packet for Phase 6B."""
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.adaptive_retrieval.schemas import OrchestrationResult, Plan, Source, TaskResult


class CoverageState(StrEnum):
    SATISFIED = "SATISFIED"
    PARTIALLY_SATISFIED = "PARTIALLY_SATISFIED"
    MISSING = "MISSING"
    CONFLICTING = "CONFLICTING"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"
    INVALID = "INVALID"


class Readiness(StrEnum):
    READY = "READY"
    PARTIAL = "PARTIAL"
    UNANSWERABLE = "UNANSWERABLE"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    UNSUPPORTED = "UNSUPPORTED"
    ERROR = "ERROR"


class UnifiedEvidence(BaseModel):
    evidence_id: str
    source: Source
    source_identity: str
    task_ids: list[str]
    canonical_entities: dict[str, list[str]]
    content: dict[str, Any]
    units: dict[str, str] = Field(default_factory=dict)
    currency: str | None = None
    citation_locator: dict[str, Any]
    document_version: int | None = None
    processing_run_id: str | None = None
    business_date: str | None = None
    dataset_version: str | None = None
    operational_version: int | None = None
    projection_version: int | None = None
    retrieved_at: datetime
    freshness: str
    access_scope: str
    relevance: dict[str, Any] = Field(default_factory=dict)
    authority: str
    limitations: list[str] = Field(default_factory=list)
    quality_reasons: list[str] = Field(default_factory=list)
    original_evidence_ids: list[str] = Field(default_factory=list)


class QuarantinedEvidence(BaseModel):
    evidence_id: str
    source: Source
    reason: str


class EntityAssociation(BaseModel):
    left_type: str
    left_id: str
    right_type: str
    right_id: str
    relationship: str
    evidence_ids: list[str]
    verification: str = "CANONICAL_SQL"


class CoverageRequirement(BaseModel):
    requirement_id: str
    fact_type: str
    entity_filters: dict[str, list[str]] = Field(default_factory=dict)
    state: CoverageState
    evidence_ids: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class EvidenceConflict(BaseModel):
    classification: str
    fact_type: str
    evidence_ids: list[str]
    reason: str


class CorrectionTrace(BaseModel):
    reason: str
    task_id: str
    source: Source
    operation: str
    parameters: dict[str, Any]
    state: str
    evidence_gained: int
    provider_calls: int
    latency_ms: float


class FusionPacket(BaseModel):
    trace_id: str
    question: str
    plan: Plan
    initial: OrchestrationResult
    corrective_tasks: list[TaskResult] = Field(default_factory=list)
    evidence: list[UnifiedEvidence] = Field(default_factory=list)
    quarantined: list[QuarantinedEvidence] = Field(default_factory=list)
    associations: list[EntityAssociation] = Field(default_factory=list)
    coverage: list[CoverageRequirement] = Field(default_factory=list)
    initial_coverage: list[CoverageRequirement] = Field(default_factory=list)
    conflicts: list[EvidenceConflict] = Field(default_factory=list)
    correction: list[CorrectionTrace] = Field(default_factory=list)
    readiness: Readiness
    context: list[dict[str, Any]] = Field(default_factory=list)
    context_budget_tokens: int = 6000
    context_estimated_tokens: int = 0
    context_token_accuracy: str = "ESTIMATE"
    context_omitted_evidence: int = 0
    evidence_before_deduplication: int = 0
    evidence_after_deduplication: int = 0
    provider_calls: int = 0
    latency_ms: dict[str, float] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
