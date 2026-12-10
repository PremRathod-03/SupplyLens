import { useState } from "react";

type Hit = { chunk_id: string; score: number; chunk?: { text: string; document_id: string; page_start: number; page_end: number; section_title?: string; clause_id?: string } };
export function RetrievalLab() {
  const [query, setQuery] = useState("What are the contractual obligations when supplier S014 delays delivery?");
  const [method, setMethod] = useState<"dense" | "sparse">("sparse");
  const [data, setData] = useState<{scores: Hit[]; latency_ms: number; index: Record<string, unknown>} | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  async function run() {
    setLoading(true); setError(null);
    try { const response = await fetch(`/api/v1/retrieval/${method}`, {method:"POST", headers:{"content-type":"application/json"}, body:JSON.stringify({query,top_k:20})}); if (!response.ok) throw new Error("Retrieval service unavailable"); setData(await response.json()); }
    catch (e) { setError(e instanceof Error ? e.message : "Retrieval failed"); } finally { setLoading(false); }
  }
  return <section aria-label="Retrieval debugging lab"><h2>Retrieval Lab</h2><p>Development inspection only. Dense and BM25 scores are intentionally not combined.</p>
    <label>Query<textarea value={query} maxLength={2000} onChange={e=>setQuery(e.target.value)} /></label>
    <label>Method<select value={method} onChange={e=>setMethod(e.target.value as "dense"|"sparse")}><option value="dense">Dense · BGE</option><option value="sparse">Sparse · BM25</option></select></label>
    <button onClick={run} disabled={loading || !query.trim()}>{loading ? "Searching…" : "Run retrieval"}</button>
    {error && <p role="alert">{error}</p>}{data && <><p>{method === "dense" ? "Cosine similarity" : "BM25 relevance"}; {data.latency_ms} ms · {data.scores.length} results</p><pre>{JSON.stringify(data.index,null,2)}</pre><ol>{data.scores.map(hit=><li key={hit.chunk_id}><strong>{hit.score.toFixed(4)}</strong> · {hit.chunk?.document_id} · pages {hit.chunk?.page_start}–{hit.chunk?.page_end}<details><summary>Evidence</summary><p>{hit.chunk?.text}</p><small>Section {hit.chunk?.section_title || "—"} · Clause {hit.chunk?.clause_id || "—"}</small></details></li>)}</ol></>}
  </section>;
}
