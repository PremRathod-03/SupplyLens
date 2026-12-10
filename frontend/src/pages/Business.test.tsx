// @vitest-environment jsdom
import { afterEach, test, expect, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import App from "../App";
function mount(path: string) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
test("supplier directory links to approved products", async () => {
  vi.stubGlobal("fetch", async (url: string) =>
    Response.json(
      url.includes("suppliers/S014")
        ? {
            name: "Arbor Joinery",
            region: "Mumbai",
            status: "ACTIVE",
            products: [
              {
                sku_id: "SKU023",
                name: "Dining chair",
                unit_cost: "4321.00",
                lead_time_days: 4,
              },
            ],
          }
        : {
            items: [
              {
                supplier_id: "S014",
                name: "Arbor Joinery",
                region: "Mumbai",
                status: "ACTIVE",
                approved_products: 1,
              },
            ],
            total: 1,
          },
    ),
  );
  mount("/suppliers");
  expect(screen.getByText("Loading records…")).toBeTruthy();
  fireEvent.click(await screen.findByRole("link", { name: "S014" }));
  expect(await screen.findByText("Dining chair")).toBeTruthy();
});
test("failed request has a readable status", async () => {
  vi.stubGlobal("fetch", async () => new Response(null, { status: 503 }));
  mount("/inventory");
  expect(await screen.findByText(/Unable to load records/)).toBeTruthy();
});
