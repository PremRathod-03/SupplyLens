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

type Packet = {
  trace_id: string; readiness: string; initial: Result;
  evidence: Array<{ evidence_id: string; source: string; source_identity: string;
    canonical_entities: Record<string, string[]>; citation_locator: Record<string, unknown>;
    content: Record<string, unknown>; freshness: string; authority: string;
    quality_reasons: string[]; limitations: string[] }>;
  associations: Array<{ left_type: string; left_id: string; right_type: string;
    right_id: string; relationship: string; evidence_ids: string[] }>;
  coverage: Array<{ requirement_id: string; fact_type: string; state: string;
    evidence_ids: string[]; reasons: string[] }>;
  initial_coverage: Array<{ requirement_id: string; state: string }>;
  conflicts: Array<{ classification: string; fact_type: string; reason: string; evidence_ids: string[] }>;
  quarantined: Array<{ evidence_id: string; reason: string }>;
  correction: Array<{ task_id: string; operation: string; state: string;
    reason: string; evidence_gained: number; provider_calls: number; latency_ms: number }>;
  provider_calls: number; evidence_before_deduplication: number;
  evidence_after_deduplication: number; context_estimated_tokens: number;
  context_budget_tokens: number; context_token_accuracy: string;
  context_omitted_evidence: number; latency_ms: Record<string, number>;
  limitations: string[];
};

export function AdaptiveRetrieval({ question }: { question: string }) {
  const [packet, setPacket] = useState<Packet | null>(null);
  const result = packet?.initial ?? null;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setLoading(true);
    setPacket(null);
    setError(null);
    try {
      const response = await fetch("/api/v1/retrieval/fuse", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ question }),
      });
      if (!response.ok) throw new Error("Evidence fusion service unavailable");
      setPacket(await response.json() as Packet);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Adaptive retrieval failed");
    } finally {
      setLoading(false);
    }
  }

  return <div className="adaptive-retrieval">
    <h3>Adaptive evidence retrieval</h3>
    <p>Plans retrieval, validates source evidence and performs at most one corrective round. No business answer is generated.</p>
    <button onClick={run} disabled={loading || !question.trim()}>{loading ? "Retrieving…" : "Plan and retrieve evidence"}</button>
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite">
      <p role="status">{packet?.readiness} · {result.plan.category} · {packet?.latency_ms.total} ms · trace {result.trace_id}</p>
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
    </div>}
    {packet && <div className="fusion-packet">
      <h4>Evidence coverage</h4>
      {packet.coverage.length === 0 && <p>No supported evidence requirements were planned.</p>}
      <ul>{packet.coverage.map(item => {
        const before = packet.initial_coverage.find(row => row.requirement_id === item.requirement_id);
        return <li key={item.requirement_id}>
          <strong>{item.fact_type}: {before?.state ?? "—"} → {item.state}</strong>
          <p>Citations: {item.evidence_ids.join(", ") || "none"} · {item.reasons.join("; ")}</p>
        </li>;
      })}</ul>

      <h4>Corrective retrieval ({packet.correction.length})</h4>
      {packet.correction.length === 0 && <p>No corrective task was executed.</p>}
      <ol>{packet.correction.map(item => <li key={item.task_id}>
        <strong>{item.task_id} · {item.operation} · {item.state}</strong>
        <p>{item.reason} · {item.evidence_gained} candidates · {item.provider_calls} tool calls · {item.latency_ms} ms</p>
      </li>)}</ol>

      <h4>Validated evidence ({packet.evidence.length})</h4>
      {packet.evidence.length === 0 && <p>No validated source evidence returned.</p>}
      {["SQL", "DOCUMENT", "GRAPH"].map(source => {
        const rows = packet.evidence.filter(item => item.source === source);
        if (rows.length === 0) return null;
        return <section aria-label={source + " evidence"} key={source}>
          <h5>{source} ({rows.length})</h5>
          {rows.map(item => <details key={item.evidence_id}>
            <summary>{item.evidence_id} · {item.freshness} · {item.source_identity}</summary>
            <p>Citation locator: {JSON.stringify(item.citation_locator)}</p>
            <p>Canonical entities: {JSON.stringify(item.canonical_entities)}</p>
            <p>Authority: {item.authority}; quality: {item.quality_reasons.join(", ")}</p>
            <pre>{JSON.stringify(item.content, null, 2)}</pre>
            {item.limitations.map(limit => <p role="note" key={limit}>{limit}</p>)}
          </details>)}
        </section>;
      })}

      <h4>Verified entity associations ({packet.associations.length})</h4>
      {packet.associations.length === 0 && <p>No cross-source association was verified.</p>}
      {packet.associations.length > 0 && <details>
        <summary>Inspect verified canonical links</summary>
        <ul>{packet.associations.map((item, index) => <li key={index}>
          {item.left_type} {item.left_id} → {item.relationship} → {item.right_type} {item.right_id}
          <span> · citations {item.evidence_ids.join(", ")}</span>
        </li>)}</ul>
      </details>}

      <h4>Conflicts, freshness and provenance</h4>
      {packet.conflicts.length === 0 && packet.quarantined.length === 0 && <p>No supported conflict or invalid provenance was detected.</p>}
      {packet.conflicts.map((item, index) => <p role="alert" key={index}>
        {item.classification} · {item.fact_type} · {item.reason} · {item.evidence_ids.join(", ")}
      </p>)}
      {packet.quarantined.map((item, index) => <p role="alert" key={index}>
        Quarantined {item.evidence_id}: {item.reason}
      </p>)}
      {packet.limitations.map(item => <p role="note" key={item}>{item}</p>)}
      <p>Evidence: {packet.evidence_before_deduplication} before / {packet.evidence_after_deduplication} after deduplication.
        Context estimate: {packet.context_estimated_tokens}/{packet.context_budget_tokens} tokens
        ({packet.context_token_accuracy}); {packet.context_omitted_evidence} whole records omitted.</p>
      <p>Tool calls: {packet.provider_calls}. Routing {packet.latency_ms.routing} ms · initial retrieval {packet.latency_ms.initial_retrieval} ms · normalization {packet.latency_ms.normalization} ms · fusion/coverage {packet.latency_ms.fusion_coverage} ms · correction {packet.latency_ms.correction} ms.</p>
    </div>}
  </div>;
}
