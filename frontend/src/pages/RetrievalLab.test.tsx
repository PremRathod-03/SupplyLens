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
