"""Typed contracts shared by structured retrieval tools and the API."""

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RetrievalState(StrEnum):
    SUCCESS = "SUCCESS"
    EMPTY_RESULT = "EMPTY_RESULT"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    REJECTED_QUERY = "REJECTED_QUERY"
    TIMEOUT = "TIMEOUT"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    STALE_SOURCE = "STALE_SOURCE"


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="after")
    def valid_date_range(self):
        start = getattr(self, "start_date", None)
        end = getattr(self, "end_date", None)
        if start is not None and end is not None and start > end:
            raise ValueError("start_date must be on or before end_date")
        return self


class InventoryInput(InputModel):
    sku_id: str = Field(min_length=1, max_length=80)
    warehouse_id: str = Field(min_length=1, max_length=80)


class ProjectionInput(InventoryInput):
    horizon: int = Field(default=30, ge=1, le=90)


class SupplierPerformanceInput(InputModel):
    supplier_id: str = Field(min_length=1, max_length=80)
    start_date: date | None = None
    end_date: date | None = None


class PurchaseOrdersInput(InputModel):
    po_id: str | None = Field(default=None, max_length=80)
    po_line_id: str | None = Field(default=None, max_length=80)
    supplier_id: str | None = Field(default=None, max_length=80)
    sku_id: str | None = Field(default=None, max_length=80)
    warehouse_id: str | None = Field(default=None, max_length=80)
    status: Literal["OPEN", "PARTIAL", "CLOSED"] | None = None
    start_date: date | None = None
    end_date: date | None = None
    limit: int = Field(default=50, ge=1, le=200)


class ShipmentsInput(InputModel):
    shipment_id: str | None = Field(default=None, max_length=80)
    supplier_id: str | None = Field(default=None, max_length=80)
    sku_id: str | None = Field(default=None, max_length=80)
    warehouse_id: str | None = Field(default=None, max_length=80)
    start_date: date | None = None
    end_date: date | None = None
    limit: int = Field(default=50, ge=1, le=200)


class ProcurementSpendInput(InputModel):
    supplier_id: str | None = Field(default=None, max_length=80)
    sku_id: str | None = Field(default=None, max_length=80)
    category: str | None = Field(default=None, max_length=120)
    warehouse_id: str | None = Field(default=None, max_length=80)
    start_date: date | None = None
    end_date: date | None = None
    limit: int = Field(default=200, ge=1, le=200)


class InvoiceDiscrepancyInput(InputModel):
    invoice_id: str | None = Field(default=None, max_length=80)
    supplier_id: str | None = Field(default=None, max_length=80)
    classification: Literal[
        "MATCHED", "PENDING_RECEIPT", "REVIEW_REQUIRED", "DUPLICATE_INVOICE",
        "PRICE_MISMATCH", "QUANTITY_MISMATCH",
    ] | None = None
    limit: int = Field(default=100, ge=1, le=200)


class AlternativeSuppliersInput(InputModel):
    sku_id: str = Field(min_length=1, max_length=80)
    required_quantity: int = Field(gt=0, le=1_000_000)
    required_date: date | None = None
    supplier_id: str | None = Field(default=None, max_length=80)


class RiskDetailsInput(InputModel):
    sku_id: str | None = Field(default=None, max_length=80)
    warehouse_id: str | None = Field(default=None, max_length=80)
    supplier_id: str | None = Field(default=None, max_length=80)
    limit: int = Field(default=100, ge=1, le=200)


ToolParameters = (
    InventoryInput | ProjectionInput | SupplierPerformanceInput | PurchaseOrdersInput
    | ShipmentsInput | ProcurementSpendInput | InvoiceDiscrepancyInput
    | AlternativeSuppliersInput | RiskDetailsInput
)


class ToolExecutionRequest(InputModel):
    tool_name: str = Field(min_length=1, max_length=100)
    parameters: dict[str, Any] = Field(default_factory=dict)


class EntityResolutionRequest(InputModel):
    entity_type: Literal[
        "SUPPLIER", "PRODUCT", "WAREHOUSE", "PURCHASE_ORDER", "PURCHASE_ORDER_LINE",
        "INVOICE", "SHIPMENT", "CONTRACT",
    ]
    reference: str = Field(min_length=1, max_length=200)
    version: int | None = Field(default=None, ge=1)


class SQLProposal(InputModel):
    """Typed future-proposal boundary; it does not generate SQL."""

    user_question: str = Field(min_length=1, max_length=2_000)
    resolved_entities: dict[str, list[str]] = Field(default_factory=dict)
    proposed_sql: str = Field(min_length=1, max_length=20_000)
    parameters: dict[str, Any] = Field(default_factory=dict)
    intended_views: list[str] = Field(default_factory=list, max_length=8)
    expected_result_schema: dict[str, str] = Field(default_factory=dict)
    business_date: date | None = None


class StructuredEvidence(BaseModel):
    evidence_id: str
    source_type: Literal["SQL"] = "SQL"
    executed_tool: str
    source_record_ids: list[str]
    related_entity_ids: dict[str, list[str]]
    structured_values: dict[str, Any]
    units: dict[str, str] = Field(default_factory=dict)
    currency: str | None = None
    effective_business_date: date | None = None
    retrieved_at: datetime
    dataset_version: str | None = None
    operational_snapshot_version: int | None = None
    access_scope: Literal["LOCAL_DEMO"] = "LOCAL_DEMO"
    freshness_state: str
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class StructuredToolResponse(BaseModel):
    state: RetrievalState
    trace_id: str
    tool_name: str
    items: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[StructuredEvidence] = Field(default_factory=list)
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error_classification: str | None = None
    latency_ms: float


class EntityResolutionResponse(BaseModel):
    state: RetrievalState
    trace_id: str
    entity_type: str
    reference: str
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    error_classification: str | None = None
    latency_ms: float


class AnalyticalQueryResult(BaseModel):
    state: RetrievalState
    trace_id: str
    query_id: str
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    truncated: bool = False
    evidence: list[StructuredEvidence] = Field(default_factory=list)
    error_classification: str | None = None
    latency_ms: float
