// @vitest-environment jsdom
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { AdaptiveRetrieval } from "./AdaptiveRetrieval";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("shows selected sources, task dependencies, evidence provenance and partial status", async () => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    expect(url).toBe("/api/v1/retrieval/orchestrate");
    expect(init?.method).toBe("POST");
    return Response.json({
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
    evidence: [{ evidence_id: "DOC-1", source: "DOCUMENT", task_id: "doc-2", references: ["CONTRACT-CT014"],
      content: { chunk: { text: "Late delivery credit applies" } }, freshness: "CURRENT", limitations: [] }],
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<AdaptiveRetrieval question="What S014 contract remedies apply?" />);
  fireEvent.click(screen.getByRole("button", { name: "Plan and retrieve evidence" }));
  expect(await screen.findByText(/PARTIAL · DOCUMENT_GRAPH/)).toBeTruthy();
  expect(screen.getByText(/Graph unavailable/)).toBeTruthy();
  expect(screen.getByText(/CONTRACT-CT014/)).toBeTruthy();
  fireEvent.click(screen.getByText(/DOCUMENT · DOC-1/));
  expect(screen.getByText(/Late delivery credit applies/)).toBeTruthy();
  expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({ question: "What S014 contract remedies apply?" });
});
