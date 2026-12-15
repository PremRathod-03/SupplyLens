// @vitest-environment jsdom
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Copilot } from "./Copilot";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("shows provider status and a deterministic unavailable result without invented citations", async () => {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push(url);
    if (url.endsWith("/config")) return Response.json({ available: false, reason: "Set GROQ_API_KEY locally." });
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ question: "How much SKU023 at WH001?", history: [] });
    return Response.json({
      status: "ERROR", answer_text: "A free-tier generative provider is not configured.",
      findings: [], recommendations: [], limitations: ["Set GROQ_API_KEY locally."],
      missing_evidence: [], freshness_warnings: [], selected_route: [], resolved_entities: {},
      evidence: [], trace_id: "test", model_generated: false, provider: null,
      operational_version_start: null, operational_version_end: null,
      snapshot_consistent: false, latency_ms: {},
    });
  }));
  render(<Copilot />);
  expect(await screen.findByText(/Live generation unavailable/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Ask a business question"), {
    target: { value: "How much SKU023 at WH001?" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Ask Copilot" }));
  expect(await screen.findByText("A free-tier generative provider is not configured.")).toBeTruthy();
  expect(screen.getByText(/Deterministic service response/)).toBeTruthy();
  expect(calls).toEqual(["/api/v1/query/config", "/api/v1/query"]);
});
