"""Idempotent, bounded and versioned writes to the managed Neo4j projection."""

from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from neo4j import WRITE_ACCESS, Driver

from app.graph_retrieval.canonical import CanonicalSnapshot

NODE_LABELS = ("Supplier", "Product", "Warehouse", "Contract", "PurchaseOrder")
RELATIONSHIP_TYPES = (
    "SUPPLIES", "COMPONENT_OF", "STOCKED_AT", "HAS_CONTRACT", "ISSUED_TO", "CONTAINS"
)
_NODE_CONSTRAINTS = {
    "Supplier": "supplylens_supplier_graph_id",
    "Product": "supplylens_product_graph_id",
    "Warehouse": "supplylens_warehouse_graph_id",
    "Contract": "supplylens_contract_graph_id",
    "PurchaseOrder": "supplylens_purchase_order_graph_id",
}


def _key(projection: str, label: str, canonical_id: str) -> str:
    return f"{projection}:{label}:{canonical_id}"


def _neo_value(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _neo_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_neo_value(item) for item in value]
    return value


class GraphProjector:
    """Mutations are restricted to graph elements carrying this projection id."""

    def __init__(
        self,
        driver: Driver,
        *,
        projection_id: str = "supplylens-main",
        database: str = "neo4j",
        batch_size: int = 500,
        timeout_seconds: float = 5,
    ) -> None:
        if not 1 <= batch_size <= 1000:
            raise ValueError("batch_size must be between 1 and 1000")
        self.driver = driver
        self.projection_id = projection_id
        self.database = database
        self.batch_size = batch_size
        self.timeout_seconds = timeout_seconds

    def ensure_schema(self) -> None:
        with self.driver.session(database=self.database, default_access_mode=WRITE_ACCESS) as session:
            for label, name in _NODE_CONSTRAINTS.items():
                session.run(
                    f"CREATE CONSTRAINT {name} IF NOT EXISTS "
                    f"FOR (n:{label}) REQUIRE n.supplylens_graph_id IS UNIQUE"
                ).consume()
            session.run(
                "CREATE INDEX supplylens_projection_meta IF NOT EXISTS "
                "FOR (n:SupplyLensGraphProjection) ON (n.graph_projection)"
            ).consume()

    def _node_rows(self, snapshot: CanonicalSnapshot) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {label: [] for label in NODE_LABELS}
        for node in snapshot.nodes:
            properties = {key: _neo_value(value) for key, value in node.properties.items()}
            grouped[node.label].append({
                "key": _key(self.projection_id, node.label, node.canonical_id),
                "canonical_id": node.canonical_id,
                "properties": properties,
            })
        return grouped

    def _relationship_rows(
        self, snapshot: CanonicalSnapshot, projection_timestamp: str
    ) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {
            relationship_type: [] for relationship_type in RELATIONSHIP_TYPES
        }
        for relationship in snapshot.relationships:
            properties = {
                key: _neo_value(value) for key, value in relationship.properties.items()
            }
            properties.update({
                "source_record_id": relationship.source_record_id,
                "source_type": "POSTGRESQL",
                "dataset_version": snapshot.dataset_version,
                "operational_version": snapshot.operational_version,
                "projection_timestamp": projection_timestamp,
            })
            grouped[relationship.relationship_type].append({
                "start_key": _key(self.projection_id, relationship.start_label, relationship.start_id),
                "end_key": _key(self.projection_id, relationship.end_label, relationship.end_id),
                "source_record_id": relationship.source_record_id,
                "properties": properties,
            })
        return grouped

    def _chunks(self, values: list[dict[str, Any]]):
        for index in range(0, len(values), self.batch_size):
            yield values[index:index + self.batch_size]

    def project(self, snapshot: CanonicalSnapshot) -> dict[str, Any]:
        self.ensure_schema()
        generation = f"{snapshot.dataset_version}:{snapshot.operational_version}"
        started = datetime.now().astimezone()
        projection_timestamp = started.isoformat()
        nodes = self._node_rows(snapshot)
        relationships = self._relationship_rows(snapshot, projection_timestamp)

        def write_projection(tx):
            previous = tx.run(
                "MERGE (p:SupplyLensGraphProjection {graph_projection:$projection}) "
                "ON CREATE SET p.projection_version=0 "
                "RETURN p.projection_version AS version",
                projection=self.projection_id,
            ).single()
            projection_version = int(previous["version"] if previous else 0) + 1
            for label, rows in nodes.items():
                if not rows:
                    continue
                query = (
                    f"UNWIND $rows AS row MERGE (n:{label} "
                    "{supplylens_graph_id:row.key}) SET n += row.properties, "
                    "n.canonical_id=row.canonical_id, n.graph_projection=$projection, "
                    "n.projection_generation=$generation, n.projection_status='ACTIVE', "
                    "n.dataset_version=$dataset_version, "
                    "n.operational_version=$operational_version, "
                    "n.projection_timestamp=$projection_timestamp "
                    "RETURN count(n) AS count"
                )
                for chunk in self._chunks(rows):
                    tx.run(query, rows=chunk, projection=self.projection_id,
                           generation=generation, dataset_version=snapshot.dataset_version,
                           operational_version=snapshot.operational_version,
                           projection_timestamp=projection_timestamp).consume()

            for relationship_type, rows in relationships.items():
                if not rows:
                    continue
                query = (
                    "UNWIND $rows AS row "
                    "MATCH (a {supplylens_graph_id:row.start_key,graph_projection:$projection, "
                    "projection_generation:$generation}) "
                    "MATCH (b {supplylens_graph_id:row.end_key,graph_projection:$projection, "
                    "projection_generation:$generation}) "
                    f"MERGE (a)-[r:{relationship_type} "
                    "{graph_projection:$projection,source_record_id:row.source_record_id}]->(b) "
                    "SET r += row.properties, r.projection_generation=$generation "
                    "RETURN count(r) AS count"
                )
                for chunk in self._chunks(rows):
                    tx.run(query, rows=chunk, projection=self.projection_id,
                           generation=generation).consume()

            # Only SupplyLens-owned relationships and nodes are reconciled.
            tx.run(
                "MATCH ()-[r]->() WHERE r.graph_projection=$projection "
                "AND r.projection_generation<>$generation DELETE r",
                projection=self.projection_id, generation=generation,
            ).consume()
            tx.run(
                "MATCH (n) WHERE n.graph_projection=$projection "
                "AND n.projection_generation<>$generation "
                "SET n.projection_status='SUPERSEDED'",
                projection=self.projection_id, generation=generation,
            ).consume()

            actual_nodes = tx.run(
                "MATCH (n) WHERE n.graph_projection=$projection "
                "AND n.projection_generation=$generation "
                "RETURN labels(n)[0] AS label,count(n) AS count",
                projection=self.projection_id, generation=generation,
            ).data()
            actual_relationships = tx.run(
                "MATCH ()-[r]->() WHERE r.graph_projection=$projection "
                "AND r.projection_generation=$generation "
                "RETURN type(r) AS type,count(r) AS count",
                projection=self.projection_id, generation=generation,
            ).data()
            actual_node_counts = {row["label"]: int(row["count"]) for row in actual_nodes}
            actual_relationship_counts = {
                row["type"]: int(row["count"]) for row in actual_relationships
            }
            expected_node_counts = dict(Counter(node.label for node in snapshot.nodes))
            expected_relationship_counts = dict(
                Counter(relation.relationship_type for relation in snapshot.relationships)
            )
            if (actual_node_counts != expected_node_counts
                    or actual_relationship_counts != expected_relationship_counts):
                raise RuntimeError("Neo4j projection counts do not match canonical PostgreSQL counts")

            node_count = sum(actual_node_counts.values())
            relationship_count = sum(actual_relationship_counts.values())
            tx.run(
                "MERGE (p:SupplyLensGraphProjection {graph_projection:$projection}) "
                "SET p.dataset_version=$dataset_version, "
                "p.operational_version=$operational_version, "
                "p.projection_version=$projection_version, p.generation=$generation, "
                "p.node_count=$node_count, p.relationship_count=$relationship_count, "
                "p.projection_status='CURRENT', p.synchronized_at=$synchronized_at",
                projection=self.projection_id, dataset_version=snapshot.dataset_version,
                operational_version=snapshot.operational_version,
                projection_version=projection_version, generation=generation,
                node_count=node_count, relationship_count=relationship_count,
                synchronized_at=datetime.now().astimezone().isoformat(),
            ).consume()
            return {
                "projection_version": projection_version,
                "dataset_version": snapshot.dataset_version,
                "operational_version": snapshot.operational_version,
                "node_count": node_count,
                "relationship_count": relationship_count,
                "node_counts": actual_node_counts,
                "relationship_counts": actual_relationship_counts,
                "projection_seconds": (datetime.now().astimezone() - started).total_seconds(),
            }

        with self.driver.session(database=self.database, default_access_mode=WRITE_ACCESS) as session:
            with session.begin_transaction(timeout=self.timeout_seconds) as tx:
                result = write_projection(tx)
                tx.commit()
                return result
