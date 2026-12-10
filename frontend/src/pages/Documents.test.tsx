// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { DocumentDetail, DocumentLibrary } from "./Documents";

const doc = {
  document_id: "DOC-1", logical_id: "agreement-S014", title: "S014 supply agreement",
  document_type: "CONTRACT", supplier_id: "S014", version: 2, is_current: true,
  page_count: 2, file_size: 8412, checksum: "abc123", access_scope: "LOCAL",
  processing_status: "READY_FOR_EXTRACTION", source_classification: "SYNTHETIC_BASELINE",
  entities: [{ entity_type: "supplier", entity_id: "S014" }],
};
function mount(path = "/documents") {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={[path]}><Routes>
      <Route path="/documents" element={<DocumentLibrary />} />
      <Route path="/documents/:id" element={<DocumentDetail />} />
    </Routes></MemoryRouter>
  </QueryClientProvider>);
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("navigates from library metadata to PDF, provenance, versions and supplier", async () => {
  vi.stubGlobal("fetch", async (url: string) => Response.json(
    url.endsWith("/DOC-1") ? doc : { total: 1, items: [doc] },
  ));
  mount();
  expect(screen.getByText("Loading documents…")).toBeTruthy();
  expect(await screen.findByText("1 document")).toBeTruthy();
  expect(screen.getByRole("cell", { name: "Stored · awaiting extraction" })).toBeTruthy();
  fireEvent.click(screen.getByRole("link", { name: doc.title }));
  const content = await screen.findByRole("link", { name: "Open PDF" });
  expect(content.getAttribute("href")).toBe("/api/v1/documents/DOC-1/content");
  expect(screen.getByText(doc.checksum)).toBeTruthy();
  expect(await screen.findByRole("link", { name: "Version 2" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "S014" }).getAttribute("href")).toBe("/suppliers/S014");
});

test("applies metadata filters before pagination and reports empty matches", async () => {
  const requests: URLSearchParams[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    requests.push(new URL(url, "http://localhost").searchParams);
    return Response.json({ total: 0, items: [] });
  });
  mount("/documents?page=2");
  await screen.findByText("No documents match these filters.");
  fireEvent.change(screen.getByLabelText("Supplier ID"), { target: { value: "S014" } });
  fireEvent.change(screen.getByLabelText("Document type"), { target: { value: "CONTRACT" } });
  fireEvent.change(screen.getByLabelText("Processing status"), { target: { value: "READY_FOR_EXTRACTION" } });
  fireEvent.change(screen.getByLabelText("Search metadata"), { target: { value: "delay" } });
  await screen.findByText("No documents match these filters.");
  expect(Object.fromEntries(requests[requests.length - 1])).toEqual({
    supplier_id: "S014", document_type: "CONTRACT", status: "READY_FOR_EXTRACTION",
    q: "delay", page: "1", page_size: "15",
  });
});

test("reports a library failure and retries the query", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ total: 0, items: [] })));
  mount();
  expect(await screen.findByRole("alert")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No documents match these filters.")).toBeTruthy();
});
