import { useEffect, useState } from "react";

type Method = "dense" | "sparse" | "rrf" | "reranked";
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

const methods: Array<{ id: Method; label: string }> = [
  { id: "dense", label: "Dense · BGE" },
  { id: "sparse", label: "BM25" },
  { id: "rrf", label: "Hybrid · RRF" },
  { id: "reranked", label: "Hybrid · RRF + reranker" },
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

  useEffect(() => {
    let active = true;
    fetch("/api/v1/retrieval/config")
      .then(response => {
        if (!response.ok) throw new Error("Retrieval readiness unavailable");
        return response.json() as Promise<RetrievalConfig>;
      })
      .then(value => { if (active) setConfig(value); })
      .catch(() => { if (active) setError("Retrieval readiness unavailable"); });
    return () => { active = false; };
  }, []);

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
        <select value={method} onChange={event => { setMethod(event.target.value as Method); setData(null); }}>
          {methods.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
        </select>
      </label>
      <label>Supplier filter<input value={supplierId} onChange={event => { setSupplierId(event.target.value); setData(null); }} /></label>
      <label>Document type
        <select value={documentType} onChange={event => { setDocumentType(event.target.value); setData(null); }}>
          <option value="">All types</option><option value="CONTRACT">Contract</option>
          <option value="PURCHASE_ORDER">Purchase order</option><option value="INVOICE">Invoice</option>
        </select>
      </label>
      <label>Document ID filter<input value={documentId} onChange={event => { setDocumentId(event.target.value); setData(null); }} /></label>
      <button onClick={run} disabled={loading || !query.trim()}>{loading ? "Searching…" : "Run retrieval"}</button>
      {error && <p role="alert">{error}</p>}
      {data && <>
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
