import { useState } from "react";

type GraphNode = {
  node_id: string;
  node_type: string;
  properties: Record<string, unknown>;
};
type GraphRelationship = {
  relationship_id: string;
  relationship_type: string;
  start_node_id: string;
  end_node_id: string;
  properties: Record<string, unknown>;
};

type Props = { nodes: GraphNode[]; relationships: GraphRelationship[] };

const colors: Record<string, string> = {
  Supplier: "#0D9488",
  Product: "#2563EB",
  Warehouse: "#D97706",
  Contract: "#7C3AED",
  PurchaseOrder: "#DB2777",
};

export function GraphRelationshipView({ nodes, relationships }: Props) {
  const visibleNodes = nodes.slice(0, 36);
  const visibleIds = new Set(visibleNodes.map(node => node.node_id));
  const visibleEdges = relationships
    .filter(edge => visibleIds.has(edge.start_node_id) && visibleIds.has(edge.end_node_id))
    .slice(0, 60);
  const positions = new Map(visibleNodes.map((node, index) => [
    node.node_id,
    { x: 70 + (index % 6) * 140, y: 65 + Math.floor(index / 6) * 62 },
  ]));
  const [selection, setSelection] = useState<{ kind: "node" | "relationship"; value: GraphNode | GraphRelationship } | null>(null);

  return (
    <div className="graph-visualization" aria-label="Knowledge graph relationships">
      <p>Showing {visibleNodes.length} of {nodes.length} nodes and {visibleEdges.length} of {relationships.length} relationships.</p>
      <svg viewBox="0 0 820 450" role="img" aria-label="Interactive relationship graph">
        <defs><marker id="graph-arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
          <path d="M0,0 L0,6 L8,3 z" fill="#64748B" />
        </marker></defs>
        {visibleEdges.map(edge => {
          const start = positions.get(edge.start_node_id);
          const end = positions.get(edge.end_node_id);
          if (!start || !end) return null;
          return <g key={edge.relationship_id} className="graph-edge" tabIndex={0} role="button"
            aria-label={`${edge.relationship_type} ${edge.relationship_id}`}
            onClick={() => setSelection({ kind: "relationship", value: edge })}
            onKeyDown={event => { if (event.key === "Enter" || event.key === " ") setSelection({ kind: "relationship", value: edge }); }}>
            <line x1={start.x} y1={start.y} x2={end.x} y2={end.y}
              markerEnd="url(#graph-arrow)" />
            <title>{edge.relationship_type} · {edge.relationship_id}</title>
          </g>;
        })}
        {visibleNodes.map(node => {
          const point = positions.get(node.node_id);
          if (!point) return null;
          const title = String(node.properties.name || node.properties.sku_id || node.node_id);
          return <g key={`${node.node_type}:${node.node_id}`} className="graph-node"
            tabIndex={0} role="button" aria-label={`${node.node_type} ${node.node_id}`}
            onClick={() => setSelection({ kind: "node", value: node })}
            onKeyDown={event => { if (event.key === "Enter" || event.key === " ") setSelection({ kind: "node", value: node }); }}>
            <circle cx={point.x} cy={point.y} r="17" fill={colors[node.node_type] || "#64748B"} />
            <text x={point.x} y={point.y + 31} textAnchor="middle">{title.slice(0, 18)}</text>
            <title>{node.node_type} · {node.node_id}</title>
          </g>;
        })}
      </svg>
      <p className="graph-selection-hint">Select a node to inspect its canonical ID and properties.</p>
      {selection && <details open className="graph-selection">
        <summary>Selected {selection.kind}</summary>
        <pre>{JSON.stringify(selection.value, null, 2)}</pre>
      </details>}
    </div>
  );
}
