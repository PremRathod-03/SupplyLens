import { useState } from "react";

type Result = {
  state: string; trace_id: string;
  plan: { category: string; intents: string[]; entities: Record<string, string[]>; sources: string[];
    tasks: Array<{ task_id: string; source: string; operation: string; parameters: Record<string, unknown>; depends_on: string[] }>;
    clarification: string[]; reasons: string[] };
  tasks: Array<{ task_id: string; state: string; latency_ms: number; error?: string | null; expanded_count: number }>;
  evidence: Array<{ evidence_id: string; source: string; task_id: string; references: string[];
    content: Record<string, unknown>; freshness?: string | null; limitations: string[] }>;
  canonical_version_start?: number | null; canonical_version_end?: number | null;
  snapshot_consistent: boolean; limitations: string[];
  routing_latency_ms: number; retrieval_latency_ms: number; total_latency_ms: number;
};

export function AdaptiveRetrieval({ question }: { question: string }) {
  const [result, setResult] = useState<Result | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setLoading(true);
    setResult(null);
    setError(null);
    try {
      const response = await fetch("/api/v1/retrieval/orchestrate", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ question }),
      });
      if (!response.ok) throw new Error("Adaptive retrieval service unavailable");
      setResult(await response.json() as Result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Adaptive retrieval failed");
    } finally {
      setLoading(false);
    }
  }

  return <div className="adaptive-retrieval">
    <h3>Adaptive source retrieval</h3>
    <p>Plans and runs bounded evidence retrieval from existing sources. No business answer is generated.</p>
    <button onClick={run} disabled={loading || !question.trim()}>{loading ? "Retrieving…" : "Plan and retrieve evidence"}</button>
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite">
      <p role="status">{result.state} · {result.plan.category} · {result.total_latency_ms} ms · trace {result.trace_id}</p>
      <p>Intents: {result.plan.intents.join(", ") || "none"}</p>
      <p>Sources: {result.plan.sources.join(", ") || "none"}</p>
      <p>Resolved entities: {JSON.stringify(result.plan.entities)}</p>
      {result.plan.clarification.map(item => <p role="alert" key={item}>{item}</p>)}
      <p>Routing {result.routing_latency_ms} ms · retrieval {result.retrieval_latency_ms} ms</p>
      <p>Canonical versions: {result.canonical_version_start ?? "—"} → {result.canonical_version_end ?? "—"}; shared snapshot {result.snapshot_consistent ? "verified" : "not guaranteed"}</p>
      <h4>Retrieval plan and task status</h4>
      <ol>{result.plan.tasks.map(task => {
        const outcome = result.tasks.find(item => item.task_id === task.task_id);
        return <li key={task.task_id}><strong>{task.task_id} · {task.source} · {task.operation}</strong>
          {` · ${outcome?.state || "PENDING"} · ${outcome?.latency_ms ?? 0} ms`}
          {task.depends_on.length > 0 && ` · after ${task.depends_on.join(", ")}`}
          {outcome?.expanded_count ? ` · ${outcome.expanded_count} bounded lookups` : ""}
          {outcome?.error && <p role="alert">{outcome.error}</p>}
          <details><summary>Validated parameters</summary><pre>{JSON.stringify(task.parameters, null, 2)}</pre></details>
        </li>;
      })}</ol>
      {result.limitations.map(item => <p role="note" key={item}>{item}</p>)}
      <h4>Source evidence ({result.evidence.length})</h4>
      {result.evidence.length === 0 && <p>No source evidence returned.</p>}
      {result.evidence.map(item => <details key={`${item.task_id}:${item.evidence_id}`}>
        <summary>{item.source} · {item.evidence_id} · {item.freshness || "UNKNOWN"}</summary>
        <p>Source references: {item.references.join(", ") || "none"}</p>
        <pre>{JSON.stringify(item.content, null, 2)}</pre>
        {item.limitations.map(limit => <p role="note" key={limit}>{limit}</p>)}
      </details>)}
    </div>}
  </div>;
}
