"""Only named, typed graph tools are publicly invocable."""

from dataclasses import dataclass
from typing import Type

from pydantic import BaseModel

from app.graph_retrieval.schemas import (
    AlternativeSupplierInput,
    ComponentInput,
    DependencyPathInput,
    ProductInput,
    SupplierBusinessRelationshipsInput,
    SupplierInput,
    WarehouseExposureInput,
)


@dataclass(frozen=True)
class GraphToolDefinition:
    name: str
    description: str
    input_model: Type[BaseModel]
    max_hops: int
    max_results: int

    def public_schema(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_model.model_json_schema(),
            "max_hops": self.max_hops,
            "max_results": self.max_results,
        }


GRAPH_TOOLS = {
    tool.name: tool
    for tool in (
        GraphToolDefinition(
            "get_supplier_dependencies",
            "Direct supplier-product associations and supported downstream finished-product BOM dependencies.",
            SupplierInput, 3, 100,
        ),
        GraphToolDefinition(
            "get_product_dependencies",
            "Approved and unapproved supplier links, required components and policy-backed warehouse relationships for a product.",
            ProductInput, 3, 100,
        ),
        GraphToolDefinition(
            "get_component_impact",
            "Finished products connected by canonical component-of BOM records.",
            ComponentInput, 3, 100,
        ),
        GraphToolDefinition(
            "get_warehouse_exposure",
            "Inventory-policy warehouses reachable from a supplier or product through supported dependencies.",
            WarehouseExposureInput, 3, 100,
        ),
        GraphToolDefinition(
            "get_alternative_supplier_paths",
            "Graph-supported approved supplier candidates, each checked by the canonical SQL feasibility tool.",
            AlternativeSupplierInput, 1, 100,
        ),
        GraphToolDefinition(
            "get_dependency_path",
            "Bounded paths between exact canonical entities over the fixed supply-chain relationship allowlist.",
            DependencyPathInput, 3, 100,
        ),
        GraphToolDefinition(
            "get_supplier_business_relationships",
            "Canonical supplier contracts, purchase orders and associated supplied products.",
            SupplierBusinessRelationshipsInput, 1, 100,
        ),
    )
}


def list_graph_tools() -> list[dict]:
    return [GRAPH_TOOLS[name].public_schema() for name in sorted(GRAPH_TOOLS)]
