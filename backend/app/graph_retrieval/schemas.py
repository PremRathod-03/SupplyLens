"""Typed public contracts for the fixed graph retrieval tool surface."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EntityType = Literal["SUPPLIER", "PRODUCT", "WAREHOUSE", "CONTRACT", "PURCHASE_ORDER"]


class GraphInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SupplierInput(GraphInput):
    supplier_id: str = Field(min_length=1, max_length=120)


class ProductInput(GraphInput):
    product_id: str = Field(min_length=1, max_length=120)


class ComponentInput(GraphInput):
    component_id: str = Field(min_length=1, max_length=120)


class WarehouseExposureInput(GraphInput):
    entity_type: Literal["SUPPLIER", "PRODUCT"]
    entity_id: str = Field(min_length=1, max_length=120)


class AlternativeSupplierInput(GraphInput):
    product_id: str = Field(min_length=1, max_length=120)
    disrupted_supplier_id: str = Field(min_length=1, max_length=120)
    required_quantity: int = Field(gt=0, le=1_000_000)
    required_date: date | None = None


class DependencyPathInput(GraphInput):
    start_type: EntityType
    start_id: str = Field(min_length=1, max_length=120)
    end_type: EntityType
    end_id: str = Field(min_length=1, max_length=120)
    max_hops: int = Field(default=3, ge=1, le=3)
    max_paths: int = Field(default=20, ge=1, le=100)


class SupplierBusinessRelationshipsInput(GraphInput):
    supplier_id: str = Field(min_length=1, max_length=120)
    limit: int = Field(default=50, ge=1, le=100)


class GraphExecutionRequest(GraphInput):
    tool_name: str = Field(min_length=1, max_length=100)
    parameters: dict[str, Any] = Field(default_factory=dict)


class GraphNodeEvidence(BaseModel):
    node_id: str
    node_type: str
    properties: dict[str, Any]


class GraphRelationshipEvidence(BaseModel):
    relationship_id: str
    relationship_type: str
    start_node_id: str
    end_node_id: str
    properties: dict[str, Any]


class GraphPathEvidence(BaseModel):
    node_ids: list[str]
    relationship_ids: list[str]
    relationship_types: list[str]


class GraphEvidence(BaseModel):
    evidence_id: str
    source_type: Literal["GRAPH"] = "GRAPH"
    tool_identity: str
    node_identifiers: list[str]
    node_types: list[str]
    relationship_identifiers: list[str]
    relationship_types: list[str]
    dependency_paths: list[GraphPathEvidence]
    source_record_references: list[str]
    related_business_entities: list[dict[str, str]]
    dataset_version: str | None
    projection_version: int | None
    freshness_state: Literal["CURRENT", "PENDING", "STALE", "FAILED", "UNAVAILABLE"]
    access_scope: Literal["LOCAL_DEMO"] = "LOCAL_DEMO"
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class GraphToolResponse(BaseModel):
    state: Literal[
        "SUCCESS", "EMPTY_RESULT", "CLARIFICATION_REQUIRED", "REJECTED_QUERY",
        "STALE_SOURCE", "EXECUTION_FAILED",
    ]
    trace_id: str
    tool_name: str
    latency_ms: float
    freshness_state: Literal["CURRENT", "PENDING", "STALE", "FAILED", "UNAVAILABLE"]
    access_scope: Literal["LOCAL_DEMO"] = "LOCAL_DEMO"
    nodes: list[GraphNodeEvidence] = Field(default_factory=list)
    relationships: list[GraphRelationshipEvidence] = Field(default_factory=list)
    paths: list[GraphPathEvidence] = Field(default_factory=list)
    evidence: GraphEvidence | None = None
    sql_verification: dict[str, Any] | None = None
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    error_classification: str | None = None
    limitations: list[str] = Field(default_factory=list)
