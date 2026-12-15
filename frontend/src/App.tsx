import { ControlTower, ProcurementWorkspace, Records, SupplierDetail } from "./pages/Business";
import { InventoryProjection, RiskWorkspace } from "./pages/Operational";
import { useQuery } from "@tanstack/react-query";
import { NavLink, Route, Routes } from "react-router-dom";
import { SystemStatus } from "./components/SystemStatus";
import { DocumentLibrary, DocumentDetail } from "./pages/Documents";
import { RetrievalLab } from "./pages/RetrievalLab";
import { Copilot } from "./pages/Copilot";

const modules = [
  ["Overview", "/", "Operational reporting"],
  ["Suppliers", "/suppliers", "Supplier performance monitoring"],
  ["Procurement", "/procurement", "Purchase orders and invoice reconciliation"],
  ["Inventory", "/inventory", "Warehouse inventory projections"],
  ["Risk Monitor", "/risk", "Supplier disruption analysis"],
  ["Documents", "/documents", "Enterprise document library"],
  ["AI Copilot", "/copilot", "Evidence-grounded business questions"],
  ["Evaluation Lab", "/evaluation", "This workspace will evaluate retrieval relevance, citation accuracy and answer quality."],
];

export default function App() {
  const summary = useQuery({queryKey: ["business", "dataset/summary"], queryFn: async ({signal}) => {
    const res = await fetch("/api/v1/dataset/summary", {signal});
    if (!res.ok) throw new Error("Dataset unavailable");
    return res.json() as Promise<{source_type: string; reference_date: string}>;
  }});
  return (
    <div className="layout">
      <a className="skip" href="#workspace">Skip to workspace</a>
      <aside>
        <strong className="brand">SupplyLens AI</strong>
        <p className="tagline">See beyond the supply chain.</p>
        <nav aria-label="Workspace">
          {modules.map(([name, path]) => (
            <NavLink key={path} end={path === "/"} to={path}>
              {name}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main id="workspace" tabIndex={-1}>
        <header className="shell-header"><strong>Arbor Furniture Distribution Pvt. Ltd.</strong>
        <span>{summary.data?.source_type} {summary.data?.reference_date || (summary.isError ? "Dataset unavailable" : "Loading dataset…")}</span>
        <details><summary>System health</summary><SystemStatus /></details></header>
        <Routes>
          <Route path="/documents/:id" element={<DocumentDetail />} />
          <Route path="/suppliers/:id" element={<SupplierDetail />} />
          {modules.map(([name, path, feature]) => (
            <Route
              key={path}
              path={path}
              element={
                <>
                  <h1>{name}</h1>
                  {path === "/" ? (
                    <>
                      <ControlTower />
                    </>
                  ) : path === "/suppliers" ? (
                    <Records resource="suppliers" title="Supplier directory" />
                  ) : path === "/inventory" ? (
                    <><InventoryProjection /><Records resource="inventory" title="Stock by warehouse" /></>
                  ) : path === "/procurement" ? (
                    <>
                      <ProcurementWorkspace />
                    </>
                  ) : path === "/risk" ? (
                    <RiskWorkspace />
                  ) : path === "/documents" ? (
                    <DocumentLibrary />
                  ) : path === "/evaluation" ? (
                    <RetrievalLab />
                  ) : path === "/copilot" ? (
                    <Copilot />
                  ) : (
                    <section>
                      <small>Planned module</small>
                      <p>{feature}</p>
                    </section>
                  )}
                </>
              }
            />
          ))}
          <Route path="*" element={<h1>Page not found</h1>} />
        </Routes>
      </main>
    </div>
  );
}
