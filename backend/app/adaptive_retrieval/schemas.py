"""Typed plans and evidence envelopes for local adaptive retrieval."""
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Source(StrEnum):
    DOCUMENT = "DOCUMENT"
    SQL = "SQL"
    GRAPH = "GRAPH"


class Intent(StrEnum):
    INVENTORY_LOOKUP = "INVENTORY_LOOKUP"
    INVENTORY_PROJECTION = "INVENTORY_PROJECTION"
    SUPPLIER_PERFORMANCE = "SUPPLIER_PERFORMANCE"
    PURCHASE_ORDER_LOOKUP = "PURCHASE_ORDER_LOOKUP"
    SHIPMENT_LOOKUP = "SHIPMENT_LOOKUP"
    PROCUREMENT_SPEND = "PROCUREMENT_SPEND"
    INVOICE_RECONCILIATION = "INVOICE_RECONCILIATION"
    ALTERNATIVE_SUPPLIER = "ALTERNATIVE_SUPPLIER"
    RISK_ASSESSMENT = "RISK_ASSESSMENT"
    CONTRACT_LOOKUP = "CONTRACT_LOOKUP"
    DEPENDENCY_ANALYSIS = "DEPENDENCY_ANALYSIS"
    WAREHOUSE_EXPOSURE = "WAREHOUSE_EXPOSURE"
    DISRUPTION_ANALYSIS = "DISRUPTION_ANALYSIS"
    MULTI_SOURCE_ANALYSIS = "MULTI_SOURCE_ANALYSIS"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


class State(StrEnum):
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    EMPTY_RESULT = "EMPTY_RESULT"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    UNSUPPORTED = "UNSUPPORTED"
    STALE_SOURCE = "STALE_SOURCE"
    UNAVAILABLE = "UNAVAILABLE"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,30}$")
    source: Source
    operation: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list, max_length=5)
    required: bool = True


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str
    question: str = Field(min_length=1, max_length=2000)
    category: str
    intents: list[Intent]
    entities: dict[str, list[str]]
    sources: list[Source]
    tasks: list[Task] = Field(max_length=6)
    clarification: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    business_date: str
    routing_method: str = "RULE_FIRST_V1"
    entity_resolution_latency_ms: float = 0
    plan_validation_latency_ms: float = 0
    access_scope: str = "LOCAL_DEMO"
    deadline_seconds: int = Field(default=45, ge=1, le=45)
    max_parallel: int = Field(default=3, ge=1, le=3)
    max_expansion: int = Field(default=3, ge=1, le=3)

    @model_validator(mode="after")
    def valid_graph(self):
        if self.access_scope != "LOCAL_DEMO" or self.deadline_seconds > 45 or self.max_parallel > 3 or self.max_expansion > 3:
            raise ValueError("Invalid access or execution limits")
        ids = [task.task_id for task in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate task")
        known = set(ids)
        for task in self.tasks:
            if not set(task.depends_on) <= known or task.task_id in task.depends_on:
                raise ValueError("Unknown or self task dependency")
        pending = {task.task_id: set(task.depends_on) for task in self.tasks}
        while pending:
            ready = {key for key, deps in pending.items() if not deps}
            if not ready:
                raise ValueError("Circular task dependency")
            pending = {key: deps - ready for key, deps in pending.items() if key not in ready}
        return self


class EvidenceEnvelope(BaseModel):
    source: Source
    task_id: str
    evidence_id: str
    related_entities: dict[str, list[str]] = Field(default_factory=dict)
    references: list[str] = Field(default_factory=list)
    content: dict[str, Any]
    units: dict[str, str] = Field(default_factory=dict)
    currency: str | None = None
    business_date: str | None = None
    dataset_version: str | None = None
    operational_version: int | None = None
    projection_version: int | None = None
    freshness: str | None = None
    access_scope: str = "LOCAL_DEMO"
    latency_ms: float = 0
    limitations: list[str] = Field(default_factory=list)


class TaskResult(BaseModel):
    task_id: str
    source: Source
    operation: str
    state: State
    latency_ms: float = 0
    evidence: list[EvidenceEnvelope] = Field(default_factory=list)
    error: str | None = None
    expanded_count: int = 0
    provider_calls: int = 0


class OrchestrationResult(BaseModel):
    state: State
    trace_id: str
    plan: Plan
    tasks: list[TaskResult] = Field(default_factory=list)
    evidence: list[EvidenceEnvelope] = Field(default_factory=list)
    canonical_version_start: int | None = None
    canonical_version_end: int | None = None
    snapshot_consistent: bool = False
    limitations: list[str] = Field(default_factory=list)
    routing_latency_ms: float = 0
    retrieval_latency_ms: float = 0
    total_latency_ms: float = 0
