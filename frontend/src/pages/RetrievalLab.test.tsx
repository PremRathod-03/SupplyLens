// @vitest-environment jsdom
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { RetrievalLab } from "./RetrievalLab";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const readiness = {
  dense: { status: "READY", model: "BGE", model_revision: "rev", eligible_chunks: 15, embedded_chunks: 15 },
  sparse: { status: "READY", algorithm: "BM25", eligible_chunks: 15 },
  hybrid: {
    rrf: { status: "AVAILABLE", dense_candidates: 20, bm25_candidates: 20, rrf_k: 60, fused_candidates: 15 },
    cross_encoder: { model: "BGE reranker", model_revision: "rev", status: "LAZY_CPU", score_type: "raw_relevance_logit" },
  },
};

test("switches to RRF and displays preserved branch ranks and evidence", async () => {
  const fetchMock = vi.fn(async (url: string) => {
    if (url.endsWith("/config")) return Response.json(readiness);
    return Response.json({
      method: "RRF",
      latency_ms: 18.3,
      components: { dense_ms: 9.2, bm25_ms: 6.8, rrf_ms: 0.1 },
      degraded: false,
      scores: [{
        rank: 1,
        score: 0.0325,
        rrf_score: 0.0325,
        rrf_rank: 1,
        dense_rank: 2,
        dense_score: 0.82,
        bm25_rank: 1,
        bm25_score: 8.2,
        chunk: {
          chunk_id: "child-1",
          text: "Notify Arbor within 24 hours of an expected delivery delay.",
          document_id: "doc-1",
          document_logical_id: "CONTRACT-CT014",
          document_title: "Supplier contract CT014",
          document_version: 1,
          document_type: "CONTRACT",
          supplier_id: "S014",
          page_start: 1,
          page_end: 1,
          section_title: "Delivery obligations",
          clause_id: "2",
        },
        parent_context: { text: "Parent context passage" },
      }],
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<RetrievalLab />);

  fireEvent.change(await screen.findByLabelText("Method"), { target: { value: "rrf" } });
  fireEvent.click(screen.getByRole("button", { name: "Run retrieval" }));

  expect(await screen.findByText(/RRF · 18.3 ms total/)).toBeTruthy();
  expect(screen.getByText("#1 · RRF 0.03250")).toBeTruthy();
  expect(screen.getByText(/Dense #2 \(0.8200\)/)).toBeTruthy();
  expect(screen.getByText(/BM25 #1 \(8.2000\)/)).toBeTruthy();
  fireEvent.click(screen.getByText("Child evidence"));
  expect(await screen.findByText("Notify Arbor within 24 hours of an expected delivery delay.")).toBeTruthy();
  expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/rrf"))).toBe(true);
  fireEvent.change(screen.getByLabelText("Method"), { target: { value: "dense" } });
  expect(screen.queryByText(/RRF · 18.3 ms total/)).toBeNull();
});

test("discloses reranker fallback rather than presenting RRF as reranked", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/config")) return Response.json(readiness);
    return Response.json({
      method: "RRF_CROSS_ENCODER",
      latency_ms: 12,
      degraded: true,
      failures: ["cross_encoder: TimeoutError: retrieval component unavailable"],
      reranker: { status: "UNAVAILABLE", fallback: "RRF top five", error: "TimeoutError: retrieval component unavailable" },
      scores: [{
        rank: 1,
        score: 0.03,
        rrf_score: 0.03,
        chunk: {
          chunk_id: "fallback-child",
          text: "fallback evidence",
          document_id: "doc-1",
          document_logical_id: "CONTRACT-CT014",
          document_title: "Supplier contract CT014",
          document_version: 1,
          page_start: 1,
          page_end: 1,
        },
      }],
    });
  }));
  render(<RetrievalLab />);

  fireEvent.change(await screen.findByLabelText("Method"), { target: { value: "reranked" } });
  fireEvent.click(screen.getByRole("button", { name: "Run retrieval" }));

  expect(await screen.findByText(/Cross-encoder unavailable; showing the documented RRF fallback/)).toBeTruthy();
  expect(screen.getByText("#1 · RRF fallback 0.03000")).toBeTruthy();
  expect(screen.getAllByRole("alert").some(element => element.textContent?.includes("Degraded retrieval"))).toBe(true);
});

test("executes a typed structured tool and discloses entity ambiguity", async () => {
  const tools = [{
    name: "get_inventory",
    description: "Canonical inventory position",
    input_schema: { required: ["sku_id", "warehouse_id"], properties: {
      sku_id: { type: "string", title: "Sku Id" },
      warehouse_id: { type: "string", title: "Warehouse Id" },
    } },
  }];
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    void init;
    if (url.endsWith("/config")) return Response.json(readiness);
    if (url.endsWith("/sql/tools")) return Response.json({ tools });
    if (url.endsWith("/sql/resolve-entities")) return Response.json({
      state: "CLARIFICATION_REQUIRED", error_classification: "AMBIGUOUS_ENTITY",
      candidates: [{ supplier_id: "S014", name: "Arbor" }, { supplier_id: "S021", name: "Arbor Logistics" }],
    });
    if (url.endsWith("/sql/execute")) return Response.json({
      state: "SUCCESS", trace_id: "trace-1", tool_name: "get_inventory", latency_ms: 4.2,
      warnings: [], candidates: [],
      items: [{ sku_id: "SKU023", warehouse_id: "WH001", ledger_on_hand: 351, available: 347 }],
      evidence: [{ evidence_id: "SQL-e1", source_record_ids: ["LEDGER-1"], freshness_state: "FRESH" }],
    });
    throw new Error("unexpected fetch");
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<RetrievalLab />);

  fireEvent.change(await screen.findByLabelText("Method"), { target: { value: "structured" } });
  fireEvent.change(await screen.findByLabelText("Sku Id"), { target: { value: "SKU023" } });
  fireEvent.change(screen.getByLabelText("Warehouse Id"), { target: { value: "WH001" } });
  fireEvent.click(screen.getByRole("button", { name: "Run structured tool" }));

  expect(await screen.findByText(/SUCCESS · get_inventory · 4.2 ms/)).toBeTruthy();
  expect(screen.getByText("351")).toBeTruthy();
  const executeCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/sql/execute"));
  expect(JSON.parse(String(executeCall?.[1]?.body)).parameters).toEqual({ sku_id: "SKU023", warehouse_id: "WH001" });

  fireEvent.change(screen.getByLabelText("Entity reference"), { target: { value: "Arbor" } });
  fireEvent.click(screen.getByRole("button", { name: "Resolve entity" }));
  expect(await screen.findByText(/CLARIFICATION_REQUIRED · AMBIGUOUS_ENTITY/)).toBeTruthy();
});

test("runs a named graph tool and lets the reviewer inspect actual nodes and provenance", async () => {
  const graphTools = [{
    name: "get_supplier_dependencies",
    description: "Direct supplier dependencies",
    input_schema: { required: ["supplier_id"], properties: { supplier_id: { type: "string", title: "Supplier Id" } } },
  }];
  const graphStatus = {
    state: "CURRENT", canonical_dataset_version: "arbor-1.0", canonical_operational_version: 7,
    projection_dataset_version: "arbor-1.0", projection_operational_version: 7,
    projection_version: 1, node_count: 563, relationship_count: 1935,
  };
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/config")) return Response.json(readiness);
    if (url.endsWith("/sql/tools")) return Response.json({ tools: [] });
    if (url.endsWith("/graph/tools")) return Response.json({ tools: graphTools });
    if (url.endsWith("/graph/status")) return Response.json(graphStatus);
    if (url.endsWith("/graph/execute")) return Response.json({
      state: "SUCCESS", trace_id: "graph-trace-1", tool_name: "get_supplier_dependencies",
      latency_ms: 8.4, freshness_state: "CURRENT", candidates: [], sql_verification: null,
      nodes: [
        { node_id: "S014", node_type: "Supplier", properties: { supplier_id: "S014", name: "Arbor Works" } },
        { node_id: "SKU023", node_type: "Product", properties: { sku_id: "SKU023", name: "Arbor Chair" } },
      ],
      relationships: [{ relationship_id: "SUPPLIES:S014:SKU023", relationship_type: "SUPPLIES",
        start_node_id: "S014", end_node_id: "SKU023", properties: { source_record_id: "S014:SKU023", approved: true } }],
      paths: [{ node_ids: ["S014", "SKU023"], relationship_ids: ["SUPPLIES:S014:SKU023"], relationship_types: ["SUPPLIES"] }],
      evidence: { evidence_id: "GRAPH-e1", source_type: "GRAPH", source_record_references: ["S014:SKU023"] },
      limitations: [],
    });
    throw new Error(`unexpected fetch ${String(init?.method || "GET")}: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<RetrievalLab />);

  fireEvent.change(await screen.findByLabelText("Method"), { target: { value: "graph" } });
  fireEvent.click(await screen.findByRole("button", { name: "Run graph tool" }));
  expect(await screen.findByText(/SUCCESS · get_supplier_dependencies · freshness CURRENT/)).toBeTruthy();
  expect(screen.getByRole("img", { name: "Interactive relationship graph" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Supplier S014" }));
  expect(screen.getByText("Selected node")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /SUPPLIES SUPPLIES:S014:SKU023/ }));
  expect(screen.getAllByText(/S014:SKU023/).length).toBeGreaterThan(0);
  const executeCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/graph/execute"));
  expect(JSON.parse(String(executeCall?.[1]?.body)).parameters).toEqual({ supplier_id: "S014" });
});
