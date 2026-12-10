import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "@fontsource-variable/inter";
import "./style.css";
import App from "./App";
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={new QueryClient({defaultOptions: {queries: {staleTime: 60000, retry: 1}}})}>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </QueryClientProvider>,
);
