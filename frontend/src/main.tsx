import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "@fontsource-variable/inter";
import "./style.css";
import App from "./App";
import { useState } from "react";
import { setToken } from "./session";
function SessionApp() {
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  if (ready) return <App />;
  return <main><h1>SupplyLens AI</h1><p>Enter an access token if authentication is enabled.</p>
    <form onSubmit={async e => { e.preventDefault(); setToken(value);
      try { const res = await fetch("/api/v1/health/ready");
        if (!res.ok) throw Error(); setReady(true); setValue("");
      } catch { setError("Access or service unavailable. Check your token and database."); }
    }}><label>Access token <input type="password" value={value} onChange={e => setValue(e.target.value)} /></label>
    <button>Open workspace</button>{error && <p role="alert">{error}</p>}</form></main>;
}
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={new QueryClient({defaultOptions: {queries: {staleTime: 60000, retry: 1}}})}>
    <BrowserRouter>
      <SessionApp />
    </BrowserRouter>
  </QueryClientProvider>,
);
