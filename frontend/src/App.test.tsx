// @vitest-environment jsdom
import { afterEach, test, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
afterEach(() => vi.unstubAllGlobals());
test("renders the risk route from its API", async () => {
  vi.stubGlobal("fetch", async () => Response.json({ items: [] }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={["/risk"]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(screen.getByRole("heading", { name: "Risk Monitor" })).toBeTruthy();
  expect(await screen.findByText("Risk alerts")).toBeTruthy();
});
