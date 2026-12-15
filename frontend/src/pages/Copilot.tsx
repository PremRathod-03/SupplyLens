import { useEffect, useState } from "react";

type Evidence = {
  evidence_id: string; source: string; source_identity: string;
  citation_locator: Record<string, unknown>; canonical_entities: Record<string, string[]>;
  content: Record<string, unknown>; freshness: string; limitations: string[];
};
type Finding = { text: string; evidence_ids: string[] };
type Answer = {
  status: string; answer_text: string; findings: Finding[]; recommendations: Finding[];
  limitations: string[]; missing_evidence: string[]; freshness_warnings: string[];
  selected_route: string[]; resolved_entities: Record<string, string[]>;
  evidence: Evidence[]; trace_id: string; model_generated: boolean;
  provider: { provider: string; model: string; calls: number; input_tokens: number;
    output_tokens: number; latency_ms: number } | null;
  operational_version_start: number | null; operational_version_end: number | null;
  snapshot_consistent: boolean; latency_ms: Record<string, number>;
  repair_attempts: number; repair_method: string | null;
};
type Turn = { question: string; resolved_entities: Record<string, string[]>; operational_version: number | null };
const suggestions = [
  "How much SKU023 inventory is available at WH001?",
  "What late delivery credit applies under S014 contract?",
  "Which products depend on S014?",
  "What is the relationship between PO0073 and PL0218?",
];

export function Copilot() {
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<Turn[]>([]);
  const [answers, setAnswers] = useState<Array<{ question: string; answer: Answer }>>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [availability, setAvailability] = useState<{ available: boolean; reason: string } | null>(null);
  const [notice, setNotice] = useState("");
  function exportAnalysis(question: string, answer: Answer) {
    const content = `${question}\n${answer.status}\n\n${answer.answer_text}\n\nSources\n` +
      answer.evidence.map(e => `${e.evidence_id} · ${e.source_identity} · ${e.freshness}\n${JSON.stringify(e.citation_locator)}\n${JSON.stringify(e.content, null, 2)}`).join("\n\n") +
      `\n\nLimitations\n${[...answer.freshness_warnings, ...answer.limitations, ...answer.missing_evidence].join("\n")}`;
    const url = URL.createObjectURL(new Blob([content], { type: "text/plain" }));
    const link = document.createElement("a"); link.href = url; link.download = "supplylens-analysis.txt";
    link.click(); URL.revokeObjectURL(url);
  }
  useEffect(() => {
    fetch("/api/v1/query/config").then(response => response.json())
      .then(data => setAvailability(data as { available: boolean; reason: string }))
      .catch(() => setAvailability({ available: false, reason: "Provider configuration unavailable." }));
  }, []);

  async function ask(value = question) {
    const trimmed = value.trim();
    if (!trimmed || loading) return;
    setLoading(true); setError(null);
    try {
      const response = await fetch("/api/v1/query", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ question: trimmed, history: history.slice(-3) }),
      });
      if (!response.ok) throw new Error("The query service could not complete this request.");
      const answer = await response.json() as Answer;
      setAnswers(current => [...current, { question: trimmed, answer }]);
      setHistory(current => [...current, { question: trimmed,
        resolved_entities: answer.resolved_entities, operational_version: answer.operational_version_end }].slice(-3));
      setQuestion("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Query failed.");
    } finally { setLoading(false); }
  }

  return <section className="copilot">
    <h2>Evidence-grounded AI Copilot</h2>
    <p>Answers use current authorized evidence. Citations open the exact retrieved record. Business actions always require human approval.</p>
    {availability && !availability.available && <p role="status" className="copilot-warning">
      Live generation unavailable: {availability.reason}
    </p>}
    <div className="copilot-suggestions" aria-label="Suggested business questions">
      {suggestions.map(item => <button type="button" key={item}
        onClick={() => { setQuestion(item); void ask(item); }} disabled={loading}>{item}</button>)}
    </div>
    {answers.length > 0 && <button type="button" disabled={loading} onClick={() => {
      setAnswers([]); setHistory([]); setQuestion(""); setError(null); setNotice("");
    }}>Reset conversation</button>}
    {answers.length === 0 && <p>Choose a suggested question or ask about a business record.</p>}
    <form onSubmit={event => { event.preventDefault(); void ask(); }}>
      <label htmlFor="copilot-question">Ask a business question</label>
      <textarea id="copilot-question" value={question} onChange={event => setQuestion(event.target.value)}
        maxLength={2000} rows={3} placeholder="Ask about inventory, suppliers, contracts or dependencies…" />
      <button type="submit" disabled={!question.trim() || loading}>{loading ? "Retrieving and verifying…" : "Ask Copilot"}</button>
    </form>
    {loading && <p role="status">Retrieving authorized evidence, generating and checking citations…</p>}
    {error && <p role="alert">{error}</p>}
    <div aria-live="polite">
      {answers.map(({ question: asked, answer }, index) => <article className="copilot-turn" key={index}>
        <h3>{asked}</h3>
        <p><strong>{answer.status}</strong> · {answer.model_generated
          ? "Live model response: " + answer.provider?.provider + " / " + answer.provider?.model
          : "Deterministic service response"} · trace {answer.trace_id}</p>
        <p className="copilot-answer" style={{whiteSpace:"pre-wrap"}}>{answer.answer_text}</p>
        <div className="filters"><button type="button" onClick={async () => {
          try { await navigator.clipboard.writeText(answer.answer_text); setNotice("Answer copied."); }
          catch { setNotice("Clipboard unavailable; select the answer to copy."); }
        }}>Copy answer</button><button type="button" onClick={() => exportAnalysis(asked, answer)}>Download cited analysis</button></div>
        {answer.findings.length > 0 && <div><h4>Verified findings</h4><ul>
          {answer.findings.map((item, i) => <li key={i}>{item.text}
            <span> · {item.evidence_ids.join(", ")}</span></li>)}
        </ul></div>}
        {answer.recommendations.length > 0 && <div><h4>For human review</h4><ul>
          {answer.recommendations.map((item, i) => <li key={i}>{item.text}
            <span> · {item.evidence_ids.join(", ")}</span></li>)}
        </ul></div>}
        {answer.missing_evidence.length > 0 && <p role="note">Missing evidence: {answer.missing_evidence.join(", ")}</p>}
        {answer.freshness_warnings.map((item, i) => <p role="alert" key={i}>{item}</p>)}
        {answer.limitations.map((item, i) => <p role="note" key={i}>{item}</p>)}
        <p>Route: {answer.selected_route.join(" → ") || "none"} · operational version
          {answer.operational_version_start ?? "—"} → {answer.operational_version_end ?? "—"}
          · shared snapshot {answer.snapshot_consistent ? "verified" : "not guaranteed"}
          · {answer.latency_ms.total ?? "—"} ms
          {answer.provider && " · " + answer.provider.calls + " model call(s), " + answer.provider.input_tokens + " input / " + answer.provider.output_tokens + " output tokens"}
          {answer.repair_attempts > 0 && " · " + answer.repair_attempts + " answer repair (" + answer.repair_method + ")"}
        </p>
        {answer.evidence.length > 0 && <details><summary>Inspect authorized source citations ({answer.evidence.length})</summary>
          {answer.evidence.map(item => <details key={item.evidence_id}>
            <summary>{item.evidence_id} · {item.source} · {item.freshness}</summary>
            <p>Source: {item.source_identity}</p>
            <p>Locator: {JSON.stringify(item.citation_locator)}</p>
            <p>Canonical entities: {JSON.stringify(item.canonical_entities)}</p>
            <pre>{JSON.stringify(item.content, null, 2)}</pre>
            {item.limitations.map((text, i) => <p key={i}>{text}</p>)}
          </details>)}
        </details>}
      </article>)}
    </div>
    {notice && <p role="status">{notice}</p>}
  </section>;
}
