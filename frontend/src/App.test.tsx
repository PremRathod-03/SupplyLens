// @vitest-environment jsdom
import { test, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "./App";
test("renders the supplier route and identifies its placeholder", () => {
  render(
    <MemoryRouter initialEntries={["/suppliers"]}>
      <App />
    </MemoryRouter>,
  );
  expect(screen.getByRole("heading", { name: "Suppliers" })).toBeTruthy();
  expect(screen.getByText("Planned module")).toBeTruthy();
});
