// @vitest-environment jsdom
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { AdaptiveRetrieval } from "./AdaptiveRetrieval";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("shows selected sources, task dependencies, evidence provenance and partial status", async () => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    expect(url).toBe("/api/v1/retrieval/fuse");
    expect(init?.method).toBe("POST");
    return Response.json({
    readiness: "PARTIAL", trace_id: "route-1",
    latency_ms: { total: 37, routing: 4, initial_retrieval: 20,
      normalization: 2, fusion_coverage: 1, correction: 10 },
    initial: {
    state: "PARTIAL", trace_id: "route-1", total_latency_ms: 37,
    routing_latency_ms: 4, retrieval_latency_ms: 33,
    canonical_version_start: 7, canonical_version_end: 7, snapshot_consistent: false,
    limitations: ["Required retrieval coverage is incomplete"],
    plan: { category: "DOCUMENT_GRAPH", intents: ["CONTRACT_LOOKUP", "DEPENDENCY_ANALYSIS"],
      sources: ["DOCUMENT", "GRAPH"], entities: { SUPPLIER: ["S014"] },
      clarification: [], reasons: [], tasks: [
        { task_id: "graph-1", source: "GRAPH", operation: "get_supplier_dependencies", parameters: { supplier_id: "S014" }, depends_on: [] },
        { task_id: "doc-2", source: "DOCUMENT", operation: "sparse", parameters: { supplier_id: "S014" }, depends_on: [] },
      ] },
    tasks: [
      { task_id: "graph-1", state: "UNAVAILABLE", latency_ms: 0, error: "Graph unavailable", expanded_count: 0 },
      { task_id: "doc-2", state: "SUCCESS", latency_ms: 12, expanded_count: 0 },
    ],
    evidence: [],
    },
    coverage: [
      { requirement_id: "graph-1", fact_type: "get_supplier_dependencies", state: "UNAVAILABLE",
        evidence_ids: [], reasons: ["SOURCE_UNAVAILABLE"] },
      { requirement_id: "doc-2", fact_type: "sparse", state: "PARTIALLY_SATISFIED",
        evidence_ids: ["DOC-1"], reasons: ["DOCUMENT_CANDIDATE"] },
    ],
    initial_coverage: [{ requirement_id: "graph-1", state: "UNAVAILABLE" },
      { requirement_id: "doc-2", state: "PARTIALLY_SATISFIED" }],
    correction: [{ task_id: "correction-1", operation: "rrf", state: "SUCCESS",
      reason: "DOCUMENT_CANDIDATE", evidence_gained: 1, provider_calls: 1, latency_ms: 10 }],
    evidence: [{ evidence_id: "DOC-1", source: "DOCUMENT", source_identity: "CONTRACT-CT014",
      canonical_entities: { SUPPLIER: ["S014"] }, citation_locator: { page_start: 1 },
      content: { chunk: { text: "Late delivery credit applies" } }, freshness: "CURRENT",
      authority: "DOCUMENT_LANGUAGE_OR_HISTORICAL_CONTENT",
      quality_reasons: ["PROVENANCE_VERIFIED"], limitations: [] }],
    associations: [], conflicts: [], quarantined: [], provider_calls: 2,
    evidence_before_deduplication: 2, evidence_after_deduplication: 1,
    context_estimated_tokens: 120, context_budget_tokens: 6000,
    context_token_accuracy: "ESTIMATE", context_omitted_evidence: 0,
    limitations: ["Cross-source snapshot is not guaranteed"],
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<AdaptiveRetrieval question="What S014 contract remedies apply?" />);
  fireEvent.click(screen.getByRole("button", { name: "Plan and retrieve evidence" }));
  expect(await screen.findByText(/PARTIAL · DOCUMENT_GRAPH/)).toBeTruthy();
  expect(screen.getByText(/Graph unavailable/)).toBeTruthy();
  expect(screen.getByText(/sparse: PARTIALLY_SATISFIED/)).toBeTruthy();
  expect(screen.getByText(/correction-1 · rrf · SUCCESS/)).toBeTruthy();
  fireEvent.click(screen.getByText(/DOC-1 · CURRENT/));
  expect(screen.getByText(/Late delivery credit applies/)).toBeTruthy();
  expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({ question: "What S014 contract remedies apply?" });
});
