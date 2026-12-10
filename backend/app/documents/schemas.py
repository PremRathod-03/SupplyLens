from datetime import date, datetime
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field

EntityType = Literal["supplier", "contract", "purchase_order", "invoice", "product", "warehouse", "shipment"]
DocType = Literal["CONTRACT", "PURCHASE_ORDER", "INVOICE"]
Classification = Literal["SYNTHETIC_BASELINE", "SYNTHETIC_EVALUATION", "USER_UPLOADED"]


class Entity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_type: EntityType
    entity_id: str = Field(min_length=1, max_length=100)


class DocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    logical_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")
    document_type: DocType
    version: int = Field(ge=1, le=1000000)
    title: str = Field(min_length=1, max_length=300)
    filename: str = Field(min_length=1, max_length=180)
    supplier_id: str | None = None
    entities: list[Entity] = Field(default_factory=list, max_length=500)
    source_classification: Classification = "SYNTHETIC_BASELINE"
    access_scope: Literal["LOCAL_DEMO", "ADMIN", "EVALUATION"] = "LOCAL_DEMO"
    dataset_version: str | None = None
    template_version: str | None = None
    source_digest: str | None = None
    generated_at: datetime | None = None
    effective_date: date | None = None
    expiry_date: date | None = None


def document_id(meta: DocumentInput) -> str:
    identity = ":".join([meta.source_classification, meta.access_scope, meta.logical_id, str(meta.version)])
    return str(uuid5(NAMESPACE_URL, "supplylens:" + identity))
