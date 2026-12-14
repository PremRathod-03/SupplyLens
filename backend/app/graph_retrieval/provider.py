"""Fixed, parameterized and bounded Neo4j read queries."""

from typing import Any

from neo4j import READ_ACCESS, Driver

from app.graph_retrieval.projector import _key

_LABELS = {
    "SUPPLIER": "Supplier",
    "PRODUCT": "Product",
    "WAREHOUSE": "Warehouse",
    "CONTRACT": "Contract",
    "PURCHASE_ORDER": "PurchaseOrder",
}
_ALLOWED_PATH_RELS = "SUPPLIES|COMPONENT_OF|STOCKED_AT|HAS_CONTRACT|ISSUED_TO|CONTAINS"
_MANAGED_PROPERTIES = {
    "supplylens_graph_id", "graph_projection", "projection_generation",
    "projection_status", "dataset_version", "operational_version",
}


def _node(node: Any) -> dict:
    labels = list(node.labels)
    label = labels[0] if labels else "Unknown"
    properties = {key: value for key, value in dict(node).items() if key not in _MANAGED_PROPERTIES}
    canonical_id = str(properties.get("canonical_id", ""))
    return {"node_id": canonical_id, "node_type": label, "properties": properties}


def _relationship(relationship: Any) -> dict:
    properties = dict(relationship)
    source_record_id = str(properties.get("source_record_id", ""))
    return {
        "relationship_id": f"{relationship.type}:{source_record_id}",
        "relationship_type": relationship.type,
        "start_node_id": str(relationship.start_node.get("canonical_id", "")),
        "end_node_id": str(relationship.end_node.get("canonical_id", "")),
        "properties": properties,
    }


def _path(path: Any) -> dict:
    nodes = list(path.nodes)
    relationships = list(path.relationships)
    return {
        "node_ids": [str(node.get("canonical_id", "")) for node in nodes],
        "relationship_ids": [f"{rel.type}:{rel.get('source_record_id', '')}" for rel in relationships],
        "relationship_types": [rel.type for rel in relationships],
        "nodes": [_node(node) for node in nodes],
        "relationships": [_relationship(rel) for rel in relationships],
    }


class GraphProvider:
    def __init__(
        self, driver: Driver, *, projection_id: str = "supplylens-main",
        database: str = "neo4j", timeout_seconds: float = 4,
    ) -> None:
        self.driver = driver
        self.projection_id = projection_id
        self.database = database
        self.timeout_seconds = timeout_seconds

    def _read(self, callback):
        with self.driver.session(database=self.database, default_access_mode=READ_ACCESS) as session:
            with session.begin_transaction(timeout=self.timeout_seconds) as tx:
                result = callback(tx)
                tx.commit()
                return result

    def _key(self, entity_type: str, canonical_id: str) -> str:
        return _key(self.projection_id, _LABELS[entity_type], canonical_id)

    def lookup_entity(self, entity_type: str, canonical_id: str) -> dict | None:
        label = _LABELS[entity_type]
        key = self._key(entity_type, canonical_id)
        def read(tx):
            return tx.run(
                f"MATCH (n:{label} {{supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'}}) "
                "RETURN n LIMIT 1",
                key=key, projection=self.projection_id,
            ).single()
        record = self._read(read)
        return _node(record["n"]) if record else None

    def supplier_dependencies(self, supplier_id: str) -> dict:
        key = self._key("SUPPLIER", supplier_id)
        projection = self.projection_id
        def read(tx):
            direct = list(tx.run("""
                MATCH (s:Supplier {supplylens_graph_id:$key,graph_projection:$projection})
                    -[r:SUPPLIES {graph_projection:$projection}]->
                    (p:Product {graph_projection:$projection,projection_status:'ACTIVE'})
                WHERE s.projection_status='ACTIVE'
                RETURN s,r,p ORDER BY p.sku_id LIMIT 100
            """, key=key, projection=projection))
            paths = list(tx.run("""
                MATCH (s:Supplier {supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'})
                    -[supply:SUPPLIES {graph_projection:$projection}]->
                    (component:Product {graph_projection:$projection,projection_status:'ACTIVE'})
                MATCH path=(component)-[:COMPONENT_OF*1..3]->(finished:Product)
                WHERE finished.product_type='FINISHED_PRODUCT'
                  AND all(n IN nodes(path) WHERE n.graph_projection=$projection AND n.projection_status='ACTIVE')
                  AND all(r IN relationships(path) WHERE r.graph_projection=$projection)
                RETURN s,supply,path ORDER BY finished.sku_id LIMIT 100
            """, key=key, projection=projection))
            return direct, paths
        direct, paths = self._read(read)
        nodes, relationships, dependency_paths = [], [], []
        for row in direct:
            nodes.extend([_node(row["s"]), _node(row["p"])])
            relationships.append(_relationship(row["r"]))
            dependency_paths.append({
                "node_ids": [supplier_id, _node(row["p"])["node_id"]],
                "relationship_ids": [_relationship(row["r"])["relationship_id"]],
                "relationship_types": ["SUPPLIES"],
                "nodes": [_node(row["s"]), _node(row["p"])],
                "relationships": [_relationship(row["r"])],
            })
        for row in paths:
            path = _path(row["path"])
            nodes.extend([_node(row["s"]), *path["nodes"]])
            supply = _relationship(row["supply"])
            relationships.extend([supply, *path["relationships"]])
            dependency_paths.append({
                "node_ids": [supplier_id, *path["node_ids"]],
                "relationship_ids": [supply["relationship_id"], *path["relationship_ids"]],
                "relationship_types": ["SUPPLIES", *path["relationship_types"]],
                "nodes": [_node(row["s"]), *path["nodes"]],
                "relationships": [supply, *path["relationships"]],
            })
        return {"nodes": nodes, "relationships": relationships, "paths": dependency_paths}

    def product_dependencies(self, product_id: str) -> dict:
        key = self._key("PRODUCT", product_id)
        projection = self.projection_id
        def read(tx):
            base = tx.run("""
                MATCH (p:Product {supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'})
                RETURN p LIMIT 1
            """, key=key, projection=projection).single()
            suppliers = list(tx.run("""
                MATCH (s:Supplier {graph_projection:$projection})-[r:SUPPLIES]->
                      (p:Product {supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'})
                WHERE s.projection_status='ACTIVE' AND r.graph_projection=$projection
                RETURN s,r,p ORDER BY s.supplier_id LIMIT 100
            """, key=key, projection=projection))
            components = list(tx.run("""
                MATCH path=(component:Product)-[:COMPONENT_OF*1..3]->
                      (p:Product {supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'})
                WHERE all(n IN nodes(path) WHERE n.graph_projection=$projection AND n.projection_status='ACTIVE')
                  AND all(r IN relationships(path) WHERE r.graph_projection=$projection)
                RETURN path ORDER BY length(path),component.sku_id LIMIT 100
            """, key=key, projection=projection))
            warehouses = list(tx.run("""
                MATCH (product:Product {graph_projection:$projection,projection_status:'ACTIVE'})
                      -[r:STOCKED_AT {graph_projection:$projection}]->
                      (w:Warehouse {graph_projection:$projection,projection_status:'ACTIVE'})
                WHERE product.supplylens_graph_id=$key OR EXISTS {
                    MATCH path=(product)-[:COMPONENT_OF*1..3]->
                          (:Product {supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'})
                    WHERE all(n IN nodes(path) WHERE n.graph_projection=$projection AND n.projection_status='ACTIVE')
                      AND all(rel IN relationships(path) WHERE rel.graph_projection=$projection)
                }
                RETURN product,r,w ORDER BY product.sku_id,w.warehouse_id LIMIT 100
            """, key=key, projection=projection))
            return base, suppliers, components, warehouses
        base, suppliers, components, warehouses = self._read(read)
        if base is None:
            return {"nodes": [], "relationships": [], "paths": []}
        nodes, relationships, paths = [_node(base["p"])], [], []
        for row in suppliers:
            nodes.extend([_node(row["s"]), _node(row["p"])])
            relationships.append(_relationship(row["r"]))
        for row in components:
            path = _path(row["path"])
            nodes.extend(path["nodes"])
            relationships.extend(path["relationships"])
            paths.append(path)
        for row in warehouses:
            nodes.extend([_node(row["product"]), _node(row["w"])])
            relationships.append(_relationship(row["r"]))
        return {"nodes": nodes, "relationships": relationships, "paths": paths}

    def component_impact(self, component_id: str) -> dict:
        key = self._key("PRODUCT", component_id)
        def read(tx):
            rows = list(tx.run("""
                MATCH path=(component:Product {supplylens_graph_id:$key,graph_projection:$projection})
                    -[:COMPONENT_OF*1..3]->(finished:Product {product_type:'FINISHED_PRODUCT'})
                WHERE all(n IN nodes(path) WHERE n.graph_projection=$projection AND n.projection_status='ACTIVE')
                  AND all(r IN relationships(path) WHERE r.graph_projection=$projection)
                RETURN path ORDER BY length(path),finished.sku_id LIMIT 100
            """, key=key, projection=self.projection_id))
            return rows
        paths = [_path(row["path"]) for row in self._read(read)]
        return {
            "nodes": [node for path in paths for node in path["nodes"]],
            "relationships": [rel for path in paths for rel in path["relationships"]],
            "paths": paths,
        }

    def warehouse_exposure(self, entity_type: str, canonical_id: str) -> dict:
        if entity_type == "SUPPLIER":
            key = self._key("SUPPLIER", canonical_id)
            query = """
                MATCH (s:Supplier {supplylens_graph_id:$key,graph_projection:$projection})
                    -[supply:SUPPLIES {graph_projection:$projection}]->
                    (root:Product {graph_projection:$projection,projection_status:'ACTIVE'})
                WHERE s.projection_status='ACTIVE'
                OPTIONAL MATCH dependency=(root)-[:COMPONENT_OF*1..3]->(finished:Product)
                WHERE dependency IS NULL OR (
                    all(n IN nodes(dependency) WHERE n.graph_projection=$projection AND n.projection_status='ACTIVE')
                    AND all(r IN relationships(dependency) WHERE r.graph_projection=$projection))
                WITH s,supply,root,dependency,coalesce(finished,root) AS product
                MATCH (product {graph_projection:$projection,projection_status:'ACTIVE'})
                    -[stock:STOCKED_AT {graph_projection:$projection}]->
                    (w:Warehouse {graph_projection:$projection,projection_status:'ACTIVE'})
                RETURN s,supply,root,dependency,product,stock,w ORDER BY w.warehouse_id LIMIT 100
            """
        else:
            key = self._key("PRODUCT", canonical_id)
            query = """
                MATCH (root:Product {supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'})
                OPTIONAL MATCH dependency=(root)-[:COMPONENT_OF*1..3]->(finished:Product)
                WHERE dependency IS NULL OR (
                    all(n IN nodes(dependency) WHERE n.graph_projection=$projection AND n.projection_status='ACTIVE')
                    AND all(r IN relationships(dependency) WHERE r.graph_projection=$projection))
                WITH root,dependency,coalesce(finished,root) AS product
                MATCH (product {graph_projection:$projection,projection_status:'ACTIVE'})
                    -[stock:STOCKED_AT {graph_projection:$projection}]->
                    (w:Warehouse {graph_projection:$projection,projection_status:'ACTIVE'})
                RETURN root,dependency,product,stock,w ORDER BY w.warehouse_id LIMIT 100
            """
        def read(tx):
            return list(tx.run(query, key=key, projection=self.projection_id))
        rows = self._read(read)
        nodes, relationships, paths = [], [], []
        for row in rows:
            root_name = "root"
            nodes.append(_node(row[root_name]))
            if entity_type == "SUPPLIER":
                nodes.extend([_node(row["s"]), _node(row["product"]), _node(row["w"])])
                relationships.extend([_relationship(row["supply"]), _relationship(row["stock"])])
                node_ids = [canonical_id, _node(row["root"])["node_id"]]
                rels = [_relationship(row["supply"])]
                rel_types = ["SUPPLIES"]
                if row["dependency"] is not None:
                    dependency_path = _path(row["dependency"])
                    nodes.extend(dependency_path["nodes"])
                    relationships.extend(dependency_path["relationships"])
                    node_ids.extend(dependency_path["node_ids"][1:])
                    rels.extend(dependency_path["relationships"])
                    rel_types.extend(dependency_path["relationship_types"])
                node_ids.append(_node(row["w"])["node_id"])
                rels.append(_relationship(row["stock"]))
                rel_types.append("STOCKED_AT")
                paths.append({"node_ids": node_ids, "relationship_ids": [x["relationship_id"] for x in rels],
                              "relationship_types": rel_types, "nodes": [], "relationships": rels})
            else:
                nodes.extend([_node(row["product"]), _node(row["w"])])
                stock = _relationship(row["stock"])
                relationships.append(stock)
                path = _path(row["dependency"]) if row["dependency"] is not None else None
                if path:
                    nodes.extend(path["nodes"])
                    relationships.extend(path["relationships"])
                node_ids = path["node_ids"] if path else [canonical_id]
                rels = path["relationships"] if path else []
                node_ids = [*node_ids, _node(row["w"])["node_id"]]
                rels = [*rels, stock]
                paths.append({"node_ids": node_ids, "relationship_ids": [x["relationship_id"] for x in rels],
                              "relationship_types": [*(path["relationship_types"] if path else []), "STOCKED_AT"],
                              "nodes": path["nodes"] if path else [_node(row["root"])],
                              "relationships": rels})
        return {"nodes": nodes, "relationships": relationships, "paths": paths}

    def alternative_suppliers(self, product_id: str, disrupted_supplier_id: str) -> dict:
        key = self._key("PRODUCT", product_id)
        def read(tx):
            return list(tx.run("""
                MATCH (candidate:Supplier {graph_projection:$projection})
                      -[r:SUPPLIES {approved:true,graph_projection:$projection}]->
                      (p:Product {supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'})
                WHERE candidate.projection_status='ACTIVE'
                  AND candidate.supplier_id<>$disrupted
                RETURN candidate,r,p ORDER BY candidate.supplier_id LIMIT 100
            """, key=key, projection=self.projection_id, disrupted=disrupted_supplier_id))
        rows = self._read(read)
        return {
            "nodes": [node for row in rows for node in (_node(row["candidate"]), _node(row["p"]))],
            "relationships": [_relationship(row["r"]) for row in rows],
            "paths": [{
                "node_ids": [_node(row["candidate"])["node_id"], _node(row["p"])["node_id"]],
                "relationship_ids": [_relationship(row["r"])["relationship_id"]],
                "relationship_types": ["SUPPLIES"],
                "nodes": [_node(row["candidate"]), _node(row["p"])],
                "relationships": [_relationship(row["r"])],
            } for row in rows],
        }

    def dependency_paths(
        self, start_type: str, start_id: str, end_type: str, end_id: str,
        max_hops: int, max_paths: int,
    ) -> dict:
        start_label, end_label = _LABELS[start_type], _LABELS[end_type]
        start_key, end_key = self._key(start_type, start_id), self._key(end_type, end_id)
        # max_hops is selected from a closed literal set; it is never interpolated from SQL/Cypher input.
        bounds = {1: "1", 2: "1..2", 3: "1..3"}[max_hops]
        query = (
            f"MATCH path=(a:{start_label} {{supplylens_graph_id:$start,graph_projection:$projection,projection_status:'ACTIVE'}})"
            f"-[:{_ALLOWED_PATH_RELS}*{bounds}]-(b:{end_label} "
            "{supplylens_graph_id:$end,graph_projection:$projection}) "
            "WHERE all(n IN nodes(path) WHERE n.graph_projection=$projection AND n.projection_status='ACTIVE') "
            "AND all(r IN relationships(path) WHERE r.graph_projection=$projection) "
            "RETURN path ORDER BY length(path) LIMIT $limit"
        )
        def read(tx):
            return list(tx.run(query, start=start_key, end=end_key,
                               projection=self.projection_id, limit=max_paths))
        paths = [_path(row["path"]) for row in self._read(read)]
        return {"nodes": [n for path in paths for n in path["nodes"]],
                "relationships": [r for path in paths for r in path["relationships"]],
                "paths": paths}

    def supplier_business_relationships(self, supplier_id: str, limit: int) -> dict:
        key = self._key("SUPPLIER", supplier_id)
        projection = self.projection_id
        def read(tx):
            supplier = tx.run("MATCH (s:Supplier {supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'}) RETURN s",
                              key=key, projection=projection).single()
            products = list(tx.run("""
                MATCH (s:Supplier {supplylens_graph_id:$key,graph_projection:$projection})
                    -[r:SUPPLIES {graph_projection:$projection}]->
                    (p:Product {graph_projection:$projection,projection_status:'ACTIVE'})
                WHERE s.projection_status='ACTIVE'
                RETURN s,r,p ORDER BY p.sku_id LIMIT $limit
            """, key=key, projection=projection, limit=limit))
            contracts = list(tx.run("""
                MATCH (s:Supplier {supplylens_graph_id:$key,graph_projection:$projection})
                    -[r:HAS_CONTRACT {graph_projection:$projection}]->
                    (c:Contract {graph_projection:$projection,projection_status:'ACTIVE'})
                WHERE s.projection_status='ACTIVE'
                RETURN s,r,c ORDER BY c.contract_id,c.version LIMIT $limit
            """, key=key, projection=projection, limit=limit))
            orders = list(tx.run("""
                MATCH (po:PurchaseOrder)-[issued:ISSUED_TO]->
                      (s:Supplier {supplylens_graph_id:$key,graph_projection:$projection,projection_status:'ACTIVE'})
                WHERE po.graph_projection=$projection AND po.projection_status='ACTIVE'
                  AND issued.graph_projection=$projection
                OPTIONAL MATCH (po)-[contains:CONTAINS {graph_projection:$projection}]->
                    (p:Product {graph_projection:$projection,projection_status:'ACTIVE'})
                RETURN s,issued,po,contains,p ORDER BY po.po_id,p.sku_id LIMIT $limit
            """, key=key, projection=projection, limit=limit))
            return supplier, products, contracts, orders
        supplier, products, contracts, orders = self._read(read)
        if supplier is None:
            return {"nodes": [], "relationships": [], "paths": []}
        nodes = [_node(supplier["s"])]
        relationships = []
        paths = []
        for row in products:
            n1, n2, rel = _node(row["s"]), _node(row["p"]), _relationship(row["r"])
            nodes.extend([n1, n2])
            relationships.append(rel)
            paths.append({"node_ids": [n1["node_id"], n2["node_id"]],
                          "relationship_ids": [rel["relationship_id"]],
                          "relationship_types": ["SUPPLIES"], "nodes": [n1,n2],
                          "relationships": [rel]})
        for row in contracts:
            n1, n2, rel = _node(row["s"]), _node(row["c"]), _relationship(row["r"])
            nodes.extend([n1, n2])
            relationships.append(rel)
            paths.append({"node_ids": [n1["node_id"], n2["node_id"]],
                          "relationship_ids": [rel["relationship_id"]],
                          "relationship_types": ["HAS_CONTRACT"], "nodes": [n1,n2],
                          "relationships": [rel]})
        for row in orders:
            po, supplier_node = _node(row["po"]), _node(row["s"])
            issued = _relationship(row["issued"])
            nodes.extend([po, supplier_node])
            relationships.append(issued)
            if row["p"] is not None and row["contains"] is not None:
                product, contains = _node(row["p"]), _relationship(row["contains"])
                nodes.append(product)
                relationships.append(contains)
                paths.append({"node_ids": [po["node_id"], product["node_id"]],
                              "relationship_ids": [contains["relationship_id"]],
                              "relationship_types": ["CONTAINS"], "nodes": [po,product],
                              "relationships": [contains]})
            paths.append({"node_ids": [po["node_id"], supplier_node["node_id"]],
                          "relationship_ids": [issued["relationship_id"]],
                          "relationship_types": ["ISSUED_TO"], "nodes": [po,supplier_node],
                          "relationships": [issued]})
        return {"nodes": nodes, "relationships": relationships, "paths": paths}
