import { useEffect, useState } from "react";
import { GraphRelationshipView } from "../components/GraphRelationshipView";
import { AdaptiveRetrieval } from "../components/AdaptiveRetrieval";

type Method = "dense" | "sparse" | "rrf" | "reranked" | "structured" | "graph" | "adaptive";
type StructuredToolDefinition = {
  name: string;
  description: string;
  input_schema: { properties: Record<string, { type?: string; format?: string; default?: string | number; title?: string }>; required?: string[] };
};
type StructuredResult = {
  state: string;
  trace_id: string;
  tool_name: string;
  items: Array<Record<string, unknown>>;
  evidence: Array<Record<string, unknown>>;
  candidates: Array<Record<string, unknown>>;
  warnings: string[];
  error_classification?: string | null;
  latency_ms: number;
};
type Chunk = {
  chunk_id: string;
  text: string;
  document_id: string;
  document_logical_id: string;
  document_title: string;
  document_version: number;
  document_type?: string;
  supplier_id?: string;
  supplier_name?: string;
  page_start: number;
  page_end: number;
  section_title?: string;
  clause_id?: string;
};
type Hit = {
  rank: number;
  score: number;
  chunk: Chunk;
  parent_context?: Chunk | null;
  related_entities?: Array<{ entity_type: string; entity_id: string }>;
  dense_rank?: number | null;
  dense_score?: number | null;
  bm25_rank?: number | null;
  bm25_score?: number | null;
  rrf_rank?: number | null;
  rrf_score?: number | null;
  reranker_score?: number | null;
};
type RetrievalResponse = {
  method: string;
  scores: Hit[];
  latency_ms: number;
  components?: Record<string, number | null>;
  index?: Record<string, unknown>;
  branches?: Record<string, { status: string; candidate_count?: number; error?: string }>;
  degraded?: boolean;
  failures?: string[];
  reranker?: { status: string; error?: string; score_type?: string; fallback?: string } | null;
  retrieval_config?: Record<string, unknown>;
};
type RetrievalConfig = {
  dense: { status: string; model: string; model_revision: string; eligible_chunks: number; embedded_chunks: number };
  sparse: { status: string; algorithm: string; eligible_chunks: number };
  hybrid: {
    rrf: { status: string; dense_candidates: number; bm25_candidates: number; rrf_k: number; fused_candidates: number };
    cross_encoder: { model: string; model_revision: string; status: string; score_type: string };
  };
};
type GraphToolDefinition = {
  name: string;
  description: string;
  input_schema: { properties: Record<string, { type?: string; format?: string; title?: string; enum?: string[]; default?: string | number }>; required?: string[] };
};
type GraphStatus = {
  state: "CURRENT" | "PENDING" | "STALE" | "FAILED" | "UNAVAILABLE";
  canonical_dataset_version?: string | null;
  canonical_operational_version?: number | null;
  projection_dataset_version?: string | null;
  projection_operational_version?: number | null;
  projection_version?: number | null;
  node_count?: number;
  relationship_count?: number;
  pending_jobs?: number;
};
type GraphResult = {
  state: string;
  trace_id: string;
  tool_name: string;
  latency_ms: number;
  freshness_state: string;
  nodes: Array<{ node_id: string; node_type: string; properties: Record<string, unknown> }>;
  relationships: Array<{ relationship_id: string; relationship_type: string; start_node_id: string; end_node_id: string; properties: Record<string, unknown> }>;
  paths: Array<{ node_ids: string[]; relationship_ids: string[]; relationship_types: string[] }>;
  evidence: Record<string, unknown> | null;
  sql_verification: Record<string, unknown> | null;
  candidates: Array<Record<string, unknown>>;
  error_classification?: string | null;
  limitations: string[];
};

const methods: Array<{ id: Method; label: string }> = [
  { id: "dense", label: "Dense · BGE" },
  { id: "sparse", label: "BM25" },
  { id: "rrf", label: "Hybrid · RRF" },
  { id: "reranked", label: "Hybrid · RRF + reranker" },
  { id: "structured", label: "Structured SQL tools" },
  { id: "graph", label: "Knowledge Graph" },
  { id: "adaptive", label: "Adaptive Retrieval" },
];

export function RetrievalLab() {
  const [query, setQuery] = useState("What are the contractual obligations when supplier S014 delays delivery?");
  const [method, setMethod] = useState<Method>("sparse");
  const [data, setData] = useState<RetrievalResponse | null>(null);
  const [config, setConfig] = useState<RetrievalConfig | null>(null);
  const [supplierId, setSupplierId] = useState("");
  const [documentType, setDocumentType] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [structuredTools, setStructuredTools] = useState<StructuredToolDefinition[]>([]);
  const [structuredToolName, setStructuredToolName] = useState("get_inventory");
  const [structuredParameters, setStructuredParameters] = useState<Record<string, string>>({});
  const [structuredResult, setStructuredResult] = useState<StructuredResult | null>(null);
  const [resolveType, setResolveType] = useState("SUPPLIER");
  const [resolveReference, setResolveReference] = useState("");
  const [resolveResult, setResolveResult] = useState<Record<string, unknown> | null>(null);
  const [graphTools, setGraphTools] = useState<GraphToolDefinition[]>([]);
  const [graphToolName, setGraphToolName] = useState("get_supplier_dependencies");
  const [graphParameters, setGraphParameters] = useState<Record<string, string>>({ supplier_id: "S014" });
  const [graphStatus, setGraphStatus] = useState<GraphStatus | null>(null);
  const [graphResult, setGraphResult] = useState<GraphResult | null>(null);

  useEffect(() => {
    let active = true;
    fetch("/api/v1/retrieval/config")
      .then(response => {
        if (!response.ok) throw new Error("Retrieval readiness unavailable");
        return response.json() as Promise<RetrievalConfig>;
      })
      .then(value => { if (active) setConfig(value); })
      .catch(() => { if (active) setError("Retrieval readiness unavailable"); });
    fetch("/api/v1/retrieval/sql/tools")
      .then(response => {
        if (!response.ok) throw new Error("Structured tools unavailable");
        return response.json() as Promise<{ tools: StructuredToolDefinition[] }>;
      })
      .then(value => { if (active) setStructuredTools(Array.isArray(value.tools) ? value.tools : []); })
      .catch(() => { if (active) setError("Structured tools unavailable"); });
    fetch("/api/v1/retrieval/graph/tools")
      .then(response => {
        if (!response.ok) throw new Error("Graph tools unavailable");
        return response.json() as Promise<{ tools: GraphToolDefinition[] }>;
      })
      .then(value => { if (active) setGraphTools(Array.isArray(value.tools) ? value.tools : []); })
      .catch(() => { if (active) setError("Graph tools unavailable"); });
    fetch("/api/v1/retrieval/graph/status")
      .then(response => {
        if (!response.ok) throw new Error("Graph readiness unavailable");
        return response.json() as Promise<GraphStatus>;
      })
      .then(value => { if (active) setGraphStatus(value); })
      .catch(() => { if (active) setGraphStatus({ state: "UNAVAILABLE" }); });
    return () => { active = false; };
  }, []);

  const selectedTool = structuredTools.find(tool => tool.name === structuredToolName);
  const selectedGraphTool = graphTools.find(tool => tool.name === graphToolName);

  function selectGraphTool(name: string) {
    setGraphToolName(name);
    setGraphResult(null);
    setGraphParameters(name === "get_supplier_dependencies" ? { supplier_id: "S014" } : {});
  }

  async function runGraph() {
    setLoading(true);
    setError(null);
    setGraphResult(null);
    const properties = selectedGraphTool?.input_schema.properties || {};
    const required = new Set(selectedGraphTool?.input_schema.required || []);
    const parameters: Record<string, unknown> = {};
    for (const [name, schema] of Object.entries(properties)) {
      const raw = graphParameters[name] ?? (schema.default == null ? "" : String(schema.default));
      if (!raw && !required.has(name)) continue;
      parameters[name] = schema.type === "integer" ? Number(raw) : raw;
    }
    try {
      const response = await fetch("/api/v1/retrieval/graph/execute", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ tool_name: graphToolName, parameters }),
      });
      if (!response.ok) throw new Error("Knowledge graph service unavailable");
      setGraphResult(await response.json() as GraphResult);
      const statusResponse = await fetch("/api/v1/retrieval/graph/status");
      if (statusResponse.ok) setGraphStatus(await statusResponse.json() as GraphStatus);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Graph retrieval failed");
    } finally {
      setLoading(false);
    }
  }

  function selectStructuredTool(name: string) {
    setStructuredToolName(name);
    setStructuredResult(null);
    setStructuredParameters({});
  }

  async function runStructured() {
    setLoading(true);
    setError(null);
    setStructuredResult(null);
    const properties = selectedTool?.input_schema.properties || {};
    const required = new Set(selectedTool?.input_schema.required || []);
    const parameters: Record<string, unknown> = {};
    for (const [name, schema] of Object.entries(properties)) {
      const raw = structuredParameters[name] ?? (schema.default == null ? "" : String(schema.default));
      if (!raw && !required.has(name)) continue;
      parameters[name] = schema.type === "integer" ? Number(raw) : raw;
    }
    try {
      const response = await fetch("/api/v1/retrieval/sql/execute", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ tool_name: structuredToolName, parameters }),
      });
      if (!response.ok) throw new Error("Structured retrieval service unavailable");
      setStructuredResult(await response.json() as StructuredResult);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Structured retrieval failed");
    } finally {
      setLoading(false);
    }
  }

  async function resolveStructuredEntity() {
    setLoading(true);
    setError(null);
    setResolveResult(null);
    try {
      const response = await fetch("/api/v1/retrieval/sql/resolve-entities", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ entity_type: resolveType, reference: resolveReference }),
      });
      if (!response.ok) throw new Error("Entity resolution service unavailable");
      setResolveResult(await response.json() as Record<string, unknown>);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Entity resolution failed");
    } finally {
      setLoading(false);
    }
  }

  async function run() {
    setLoading(true);
    setError(null);
    setData(null);
    try {
      const response = await fetch(`/api/v1/retrieval/${method}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          query,
          top_k: 20,
          supplier_id: supplierId || undefined,
          document_type: documentType || undefined,
          document_id: documentId || undefined,
        }),
      });
      if (!response.ok) {
        const payload = await response.json();
        throw new Error(payload.detail || payload.error?.message || "Retrieval service unavailable");
      }
      setData(await response.json() as RetrievalResponse);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Retrieval failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="retrieval-lab" aria-label="Retrieval debugging lab">
      <h2>Retrieval Lab</h2>
      <p>Inspect source evidence from Dense, BM25, reciprocal rank fusion, or cross-encoder reranking. No answer is generated.</p>
      <p role="status">
        Dense: {config?.dense.status || "Checking"} ({config?.dense.embedded_chunks ?? 0}/{config?.dense.eligible_chunks ?? 0});
        BM25: {config?.sparse.status || "Checking"} ({config?.sparse.eligible_chunks ?? 0} eligible chunks);
        Reranker: {config?.hybrid.cross_encoder.status || "Checking"}
      </p>
      <label>Query<textarea value={query} maxLength={2000} onChange={event => { setQuery(event.target.value); setData(null); }} /></label>
      <label>Method
        <select value={method} onChange={event => { setMethod(event.target.value as Method); setData(null); setStructuredResult(null); setResolveResult(null); setGraphResult(null); }}>
          {methods.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
        </select>
      </label>
      {method !== "structured" && method !== "graph" && method !== "adaptive" && <>
      <label>Supplier filter<input value={supplierId} onChange={event => { setSupplierId(event.target.value); setData(null); }} /></label>
      <label>Document type
        <select value={documentType} onChange={event => { setDocumentType(event.target.value); setData(null); }}>
          <option value="">All types</option><option value="CONTRACT">Contract</option>
          <option value="PURCHASE_ORDER">Purchase order</option><option value="INVOICE">Invoice</option>
        </select>
      </label>
      <label>Document ID filter<input value={documentId} onChange={event => { setDocumentId(event.target.value); setData(null); }} /></label>
      <button onClick={run} disabled={loading || !query.trim()}>{loading ? "Searching…" : "Run retrieval"}</button>
      </>}
      {method === "adaptive" && <AdaptiveRetrieval key={query} question={query} />}
      {method === "structured" && <div className="structured-retrieval">
        <h3>Structured business retrieval</h3>
        <p>Runs a predefined, typed tool against canonical business records. This interface does not generate SQL or natural-language answers.</p>
        <label>Tool
          <select aria-label="Structured tool" value={structuredToolName} onChange={event => selectStructuredTool(event.target.value)}>
            {structuredTools.map(tool => <option key={tool.name} value={tool.name}>{tool.name}</option>)}
          </select>
        </label>
        {selectedTool && <>
          <p>{selectedTool.description}</p>
          {Object.entries(selectedTool.input_schema.properties).map(([name, schema]) => {
            const required = (selectedTool.input_schema.required || []).includes(name);
            const type = schema.format === "date" ? "date" : schema.type === "integer" ? "number" : "text";
            return <label key={name}>{schema.title || name}{required ? " *" : " (optional)"}
              <input aria-label={schema.title || name} type={type} min={type === "number" ? 1 : undefined}
                value={structuredParameters[name] ?? (schema.default == null ? "" : String(schema.default))}
                onChange={event => setStructuredParameters(previous => ({ ...previous, [name]: event.target.value }))} />
            </label>;
          })}
          <button onClick={runStructured} disabled={loading}>{loading ? "Retrieving…" : "Run structured tool"}</button>
        </>}
        <fieldset>
          <legend>Resolve an exact entity reference</legend>
          <label>Entity type<select aria-label="Entity type" value={resolveType} onChange={event => setResolveType(event.target.value)}>
            {["SUPPLIER", "PRODUCT", "WAREHOUSE", "PURCHASE_ORDER", "PURCHASE_ORDER_LINE", "INVOICE", "SHIPMENT", "CONTRACT"].map(type => <option key={type}>{type}</option>)}
          </select></label>
          <label>Identifier or exact name<input aria-label="Entity reference" value={resolveReference} onChange={event => setResolveReference(event.target.value)} /></label>
          <button onClick={resolveStructuredEntity} disabled={loading || !resolveReference.trim()}>Resolve entity</button>
        </fieldset>
        {structuredResult && <div aria-live="polite">
          <p role={structuredResult.state === "EMPTY_RESULT" || structuredResult.state === "CLARIFICATION_REQUIRED" ? "status" : "status"}>
            {structuredResult.state} · {structuredResult.tool_name} · {structuredResult.latency_ms} ms
            {structuredResult.error_classification && ` · ${structuredResult.error_classification}`}
          </p>
          {structuredResult.warnings.map(warning => <p role="status" key={warning}>{warning}</p>)}
          {structuredResult.items.length > 0 && <div className="table-scroll"><table><thead><tr>
            {Object.keys(structuredResult.items[0]).map(key => <th key={key}>{key.replaceAll("_", " ")}</th>)}
          </tr></thead><tbody>{structuredResult.items.map((item, index) => <tr key={index}>
            {Object.keys(structuredResult.items[0]).map(key => <td key={key}>{typeof item[key] === "object" ? JSON.stringify(item[key]) : String(item[key] ?? "—")}</td>)}
          </tr>)}</tbody></table></div>}
          {structuredResult.evidence.map((evidence, index) => <details key={index}><summary>SQL evidence {String(evidence.evidence_id || index + 1)} · {String(evidence.freshness_state || "UNKNOWN")}</summary>
            <p>Source records: {JSON.stringify(evidence.source_record_ids || [])}</p><pre>{JSON.stringify(evidence, null, 2)}</pre>
          </details>)}
        </div>}
        {resolveResult && <div role="status"><p>{String(resolveResult.state)}{resolveResult.error_classification ? ` · ${String(resolveResult.error_classification)}` : ""}</p>
          <pre>{JSON.stringify(resolveResult.candidates || [], null, 2)}</pre></div>}
      </div>}
      {method === "graph" && <div className="graph-retrieval">
        <h3>Knowledge graph retrieval</h3>
        <p>Fixed, bounded graph tools return canonical relationship evidence. Graph paths do not calculate inventory shortage or business loss.</p>
        <p role="status" aria-label="Graph readiness">
          Graph {graphStatus?.state || "CHECKING"} · {graphStatus?.node_count ?? 0} nodes · {graphStatus?.relationship_count ?? 0} relationships ·
          canonical version {graphStatus?.canonical_operational_version ?? "—"} / projection {graphStatus?.projection_operational_version ?? "—"}
        </p>
        <label>Graph tool
          <select aria-label="Graph tool" value={graphToolName} onChange={event => selectGraphTool(event.target.value)}>
            {graphTools.map(tool => <option key={tool.name} value={tool.name}>{tool.name}</option>)}
          </select>
        </label>
        {selectedGraphTool && <>
          <p>{selectedGraphTool.description}</p>
          {Object.entries(selectedGraphTool.input_schema.properties).map(([name, schema]) => {
            const required = (selectedGraphTool.input_schema.required || []).includes(name);
            const title = schema.title || name.replaceAll("_", " ");
            const type = schema.format === "date" ? "date" : schema.type === "integer" ? "number" : "text";
            return <label key={name}>{title}{required ? " *" : " (optional)"}
              {schema.enum ? <select aria-label={title} value={graphParameters[name] ?? schema.enum[0]}
                onChange={event => setGraphParameters(previous => ({ ...previous, [name]: event.target.value }))}>
                {schema.enum.map(value => <option key={value}>{value}</option>)}
              </select> : <input aria-label={title} type={type} min={type === "number" ? 1 : undefined}
                value={graphParameters[name] ?? (schema.default == null ? "" : String(schema.default))}
                onChange={event => setGraphParameters(previous => ({ ...previous, [name]: event.target.value }))} />}
            </label>;
          })}
          <button onClick={runGraph} disabled={loading}>{loading ? "Tracing graph…" : "Run graph tool"}</button>
        </>}
        {graphResult && <div aria-live="polite">
          <p role="status">{graphResult.state} · {graphResult.tool_name} · freshness {graphResult.freshness_state} · {graphResult.latency_ms} ms · trace {graphResult.trace_id}</p>
          {graphResult.error_classification && <p role="status">{graphResult.error_classification}</p>}
          {graphResult.candidates.length > 0 && <details open><summary>Entity candidates</summary><pre>{JSON.stringify(graphResult.candidates, null, 2)}</pre></details>}
          {graphResult.nodes.length > 0 && <GraphRelationshipView nodes={graphResult.nodes} relationships={graphResult.relationships} />}
          {graphResult.paths.length > 0 && <details><summary>Dependency paths ({graphResult.paths.length})</summary><pre>{JSON.stringify(graphResult.paths, null, 2)}</pre></details>}
          {graphResult.evidence && <details><summary>Graph evidence and provenance</summary><pre>{JSON.stringify(graphResult.evidence, null, 2)}</pre></details>}
          {graphResult.sql_verification && <details open><summary>Structured SQL verification</summary><pre>{JSON.stringify(graphResult.sql_verification, null, 2)}</pre></details>}
          {graphResult.limitations.map(limitation => <p role="note" key={limitation}>{limitation}</p>)}
        </div>}
      </div>}
      {error && <p role="alert">{error}</p>}
      {method !== "structured" && method !== "graph" && method !== "adaptive" && data && <>
        {data.degraded && <p role="alert">Degraded retrieval: {data.failures?.join("; ") || "a retrieval component was unavailable"}. Check component status below.</p>}
        <p>{data.method} · {data.latency_ms} ms total · {data.scores.length} evidence candidates</p>
        {data.components && <dl className="retrieval-components">
          {Object.entries(data.components).map(([name, value]) => <div key={name}><dt>{name.replaceAll("_", " ")}</dt><dd>{value == null ? "—" : `${value} ms`}</dd></div>)}
        </dl>}
        {data.branches && <p>Branches: {Object.entries(data.branches).map(([name, branch]) => `${name} ${branch.status} (${branch.candidate_count ?? 0})`).join(" · ")}</p>}
        {data.reranker?.status === "UNAVAILABLE" && <p role="alert">Cross-encoder unavailable; showing the documented RRF fallback. {data.reranker.error}</p>}
        {data.reranker?.status === "READY" && <p>Reranker scores are raw relevance logits, not probabilities.</p>}
        <pre>{JSON.stringify(data.retrieval_config || data.index || {}, null, 2)}</pre>
        <ol>{data.scores.map(hit => <li key={hit.chunk.chunk_id}>
          <strong>#{hit.rank} · {data.method === "RRF_CROSS_ENCODER" && hit.reranker_score != null
            ? `reranker ${hit.reranker_score.toFixed(4)}`
            : data.method === "RRF_CROSS_ENCODER" && data.reranker?.status === "UNAVAILABLE"
              ? `RRF fallback ${hit.rrf_score?.toFixed(5) ?? hit.score.toFixed(5)}`
              : data.method === "RRF"
                ? `RRF ${hit.rrf_score?.toFixed(5) ?? hit.score.toFixed(5)}`
                : `${hit.score.toFixed(4)} ${data.method === "Dense" ? "cosine" : "BM25"}`}</strong>
          {hit.dense_rank != null && ` · Dense #${hit.dense_rank} (${hit.dense_score?.toFixed(4)})`}
          {hit.bm25_rank != null && ` · BM25 #${hit.bm25_rank} (${hit.bm25_score?.toFixed(4)})`}
          {hit.rrf_rank != null && ` · RRF #${hit.rrf_rank}`}
          {" · "}<a href={`/documents/${encodeURIComponent(hit.chunk.document_id)}`}>{hit.chunk.document_title}</a>
          {` · ${hit.chunk.document_logical_id} · v${hit.chunk.document_version} · pages ${hit.chunk.page_start}–${hit.chunk.page_end}`}
          <details><summary>Child evidence</summary><blockquote>{hit.chunk.text}</blockquote>
            <small>Section {hit.chunk.section_title || "—"} · Clause {hit.chunk.clause_id || "—"}</small>
          </details>
          {hit.parent_context && <details><summary>Parent context</summary><p>{hit.parent_context.text}</p></details>}
          {hit.related_entities?.length ? <small>Related: {hit.related_entities.map(entity => `${entity.entity_type} ${entity.entity_id}`).join(", ")}</small> : null}
        </li>)}</ol>
      </>}
    </section>
  );
}
