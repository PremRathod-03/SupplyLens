import { useEffect, useState } from "react";

type Chunk = { chunk_id: string; text: string; document_id: string; document_title: string; document_version: number; page_start: number; page_end: number; section_title?: string; clause_id?: string };
type Hit = { rank: number; score: number; chunk: Chunk; parent_context?: Chunk | null; related_entities?: Array<{entity_type:string;entity_id:string}> };
type RetrievalConfig = { dense: {status:string; model:string; model_revision:string; eligible_chunks:number; embedded_chunks:number}; sparse:{status:string;algorithm:string;eligible_chunks:number} };
export function RetrievalLab() {
  const [query, setQuery] = useState("What are the contractual obligations when supplier S014 delays delivery?");
  const [method, setMethod] = useState<"dense" | "sparse">("sparse");
  const [data, setData] = useState<{scores: Hit[]; latency_ms: number; index: Record<string, unknown>} | null>(null);
  const [config, setConfig] = useState<RetrievalConfig | null>(null);
  const [supplierId, setSupplierId] = useState("");
  const [documentType, setDocumentType] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    let active = true;
    fetch("/api/v1/retrieval/config").then(response => {
      if (!response.ok) throw new Error("Retrieval readiness unavailable");
      return response.json() as Promise<RetrievalConfig>;
    }).then(value => { if (active) setConfig(value); }).catch(() => { if (active) setError("Retrieval readiness unavailable"); });
    return () => { active = false; };
  }, []);
  async function run() {
    setLoading(true); setError(null);
    try { const response = await fetch(`/api/v1/retrieval/${method}`, {method:"POST", headers:{"content-type":"application/json"}, body:JSON.stringify({query,top_k:20,supplier_id:supplierId||undefined,document_type:documentType||undefined,document_id:documentId||undefined})}); if (!response.ok) throw new Error("Retrieval service unavailable"); setData(await response.json()); }
    catch (e) { setError(e instanceof Error ? e.message : "Retrieval failed"); } finally { setLoading(false); }
  }
  return <section className="retrieval-lab" aria-label="Retrieval debugging lab"><h2>Retrieval Lab</h2><p>Development inspection only. Dense and BM25 scores are intentionally not combined.</p>
    <p role="status">Dense: {config?.dense.status || "Checking"} ({config?.dense.embedded_chunks ?? 0}/{config?.dense.eligible_chunks ?? 0}); BM25: {config?.sparse.status || "Checking"} ({config?.sparse.eligible_chunks ?? 0} eligible chunks)</p>
    <label>Query<textarea value={query} maxLength={2000} onChange={e=>setQuery(e.target.value)} /></label>
    <label>Method<select value={method} onChange={e=>setMethod(e.target.value as "dense"|"sparse")}><option value="dense">Dense · BGE</option><option value="sparse">Sparse · BM25</option></select></label>
    <label>Supplier filter<input value={supplierId} onChange={e=>setSupplierId(e.target.value)} /></label>
    <label>Document type<select value={documentType} onChange={e=>setDocumentType(e.target.value)}><option value="">All types</option><option value="CONTRACT">Contract</option><option value="PURCHASE_ORDER">Purchase order</option><option value="INVOICE">Invoice</option></select></label>
    <label>Document ID filter<input value={documentId} onChange={e=>setDocumentId(e.target.value)} /></label>
    <button onClick={run} disabled={loading || !query.trim()}>{loading ? "Searching…" : "Run retrieval"}</button>
    {error && <p role="alert">{error}</p>}{data && <><p>{method === "dense" ? "Cosine similarity" : "BM25 relevance"}; {data.latency_ms} ms · {data.scores.length} results</p><pre>{JSON.stringify(data.index,null,2)}</pre><ol>{data.scores.map(hit=><li key={hit.chunk.chunk_id}><strong>#{hit.rank} · {hit.score.toFixed(4)}</strong> · <a href={`/documents/${encodeURIComponent(hit.chunk.document_id)}`}>{hit.chunk.document_title}</a> · version {hit.chunk.document_version} · pages {hit.chunk.page_start}–{hit.chunk.page_end}<details><summary>Child evidence</summary><p>{hit.chunk.text}</p><small>Section {hit.chunk.section_title || "—"} · Clause {hit.chunk.clause_id || "—"}</small></details>{hit.parent_context && <details><summary>Parent context</summary><p>{hit.parent_context.text}</p></details>}{hit.related_entities?.length ? <small>Related: {hit.related_entities.map(entity=>`${entity.entity_type} ${entity.entity_id}`).join(", ")}</small> : null}</li>)}</ol></>}
  </section>;
}
